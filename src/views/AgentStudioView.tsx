import {
  lazy,
  memo,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  Background,
  BackgroundVariant,
  ConnectionLineType,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import useSWR from "swr";
import { apiGet, apiRequest, streamSSE } from "../api";
import { Icon, type Glyph } from "../components/Icons";
import { BrowserScriptStudioTab, generateClientPlaywrightCode } from "../components/studio/BrowserScriptStudioTab";
import { CapabilityConfigEditor } from "../components/studio/CapabilityConfigEditor";
import {
  ALL_FRIENDLY_CAPABILITIES,
  compileCapabilityInstructions,
  FRIENDLY_BY_ID,
  FRIENDLY_CONNECTORS,
  FRIENDLY_TOOLS,
  inferFriendlyFromRawTools,
  summarizeCapabilityConfig,
} from "../components/studio/capabilityCatalog";
import { StudioEdge, type StudioEdgeData } from "../components/studio/StudioEdge";
import { WorkflowInspector } from "../components/studio/WorkflowInspector";
import { WorkflowStepNode, type WorkflowRFNodeData } from "../components/studio/WorkflowNodes";
import {
  autoLayoutWorkflowNodes,
  DEFAULT_BLANK_WORKFLOW,
  WORKFLOW_TEMPLATES,
  wouldCreateCycle,
  type WorkflowTemplateDef,
} from "../components/studio/workflowTemplates";
import type {
  AgentActivityItem,
  AgentCanvasCapabilityConfig,
  AgentCanvasKnowledgeItem,
  AgentCatalog,
  AgentDefinition,
  ApprovalDecision,
  BrowserNavigationScript,
  ConversationSummary,
  ModelOption,
  PendingAction,
  StudioBlueprint,
  Team,
  TeamApp,
  User,
  WorkflowEdgeDef,
  WorkflowGraphDef,
  WorkflowNodeData,
  WorkflowNodeDef,
  WorkflowNodeType,
  WorkflowRunItem,
  WorkflowStepRunItem,
} from "../types";

const MarkdownBody = lazy(() => import("../components/MarkdownBody"));

type StudioMode = "specialist" | "workflow";
type RightTab = "inspector" | "cobuilder" | "test";
type DrawerTab =
  | "templates"
  | "connectors"
  | "tools"
  | "skills"
  | "knowledge"
  | "guardrails"
  | "subagents"
  | "output"
  | "wf_templates"
  | "wf_connectors"
  | "wf_tools"
  | "wf_agents"
  | "wf_logic"
  | "wf_history";
type ToolsSubTab = "simple" | "advanced";
type NodeExecState = "idle" | "running" | "done" | "approval" | "error";
type SpokeCategory = "connector" | "tool" | "skill" | "knowledge" | "guardrail" | "subagent" | "output";

interface BrainNodeData extends Record<string, unknown> {
  name: string;
  role: string;
  icon: string;
  modelLabel: string;
  visibility: string;
  approvalStatus: string;
  connectorCount: number;
  toolCount: number;
  skillCount: number;
  guardrailCount: number;
  execState: NodeExecState;
}

interface SpokeNodeData extends Record<string, unknown> {
  category: SpokeCategory;
  itemId: string;
  friendlyId?: string;
  label: string;
  subtitle: string;
  icon: Glyph;
  configurable?: boolean;
  execState: NodeExecState;
  onRemove?: (category: SpokeCategory, itemId: string, friendlyId?: string) => void;
}

const GUARDRAIL_ITEMS = [
  {
    id: "pfizer_workplace_scope",
    label: "Pfizer Workplace Scope",
    desc: "Restrict responses strictly to Pfizer Digital & workplace tasks.",
  },
  {
    id: "human_approval_writes",
    label: "Human Approval on Writes",
    desc: "Pause for explicit user approval before write tools or scripts.",
  },
  {
    id: "read_only_mode",
    label: "Read-Only Guard",
    desc: "Prevent ticket/change mutations; diagnostic reads only.",
  },
  {
    id: "pii_redaction",
    label: "PII & Secret Guard",
    desc: "Never expose Vault secrets, credentials, or raw patient PII.",
  },
] as const;

const KNOWLEDGE_ITEMS: AgentCanvasKnowledgeItem[] = [
  { id: "app-runbook", label: "Application Runbook", note: "Consult the active app's recovery runbook first." },
  { id: "team-directory", label: "Team & Escalation Roster", note: "Use team leads & members for escalation routing." },
  { id: "gxp-sop", label: "GxP / CAB Compliance Policy", note: "Enforce GxP change controls, smoke tests & backout plans." },
];

const OUTPUT_FORMATS = [
  { id: "Markdown Report", label: "Markdown Report", desc: "Structured findings, tables & root-cause summary", icon: "file" as Glyph },
  { id: "Interactive HTML Dashboard", label: "Interactive HTML Dashboard", desc: "Visual KPI cards, charts & live filters", icon: "layout" as Glyph },
  { id: "16:9 Slide Deck", label: "16:9 Slide Deck", desc: "Executive presentation deck with clear takeaways", icon: "layers" as Glyph },
  { id: "Interactive Diagram", label: "Interactive Diagram", desc: "System architecture & animated flow visual", icon: "sparkle" as Glyph },
  { id: "CSV / Table Export", label: "CSV / Table Export", desc: "Downloadable tabular dataset & metrics export", icon: "download" as Glyph },
] as const;

const ICON_CHOICES: { id: Glyph; label: string }[] = [
  { id: "sparkle", label: "Sparkle" },
  { id: "shield", label: "Shield" },
  { id: "ticket", label: "Ticket" },
  { id: "activity", label: "Telemetry" },
  { id: "database", label: "Database" },
  { id: "layout", label: "Dashboard" },
  { id: "layers", label: "Deck" },
  { id: "globe", label: "Browser" },
  { id: "code", label: "Code" },
  { id: "bookOpen", label: "Runbook" },
];

const STUDIO_EXCLUDED_SKILLS = new Set([
  "agent-orchestration",
  "prime-agent-orchestrator",
  "team-app-onboarding",
  "json-canvas",
  "skill-creator",
  "gsap-motion-studio",
  "optimus-platform-guide",
  "interactive-html-dashboard",
  "interactive-html-playground",
]);

const STARTER_BLUEPRINTS: {
  id: string;
  badge: string;
  tone: "teal" | "yellow" | "lavender" | "sky";
  friendlyIds: string[];
  configOverrides?: Record<string, AgentCanvasCapabilityConfig>;
  blueprint: StudioBlueprint;
}[] = [
  {
    id: "p1-triage",
    badge: "SRE",
    tone: "teal",
    friendlyIds: ["conn_snow_read", "conn_dynatrace_logs", "conn_snow_write"],
    blueprint: {
      name: "P1 Incident Triage Specialist",
      role: "Incident & Root-Cause Investigator",
      description: "Correlates ServiceNow incidents, Dynatrace problems/logs, and runbooks to deliver verified P1 RCA.",
      icon: "ticket",
      system_prompt:
        "You are the P1 Incident Triage Specialist for Pfizer Digital.\n1. Inspect active ServiceNow incidents and correlate with Dynatrace problems, metrics, and error logs.\n2. Cross-reference the application runbook before recommending mitigation.\n3. Always pause for human approval before posting work notes or updating tickets.",
      tools: ["list_incidents", "get_incident", "list_dynatrace_problems", "get_dynatrace_metrics", "query_dynatrace_dql", "get_app_runbook", "add_work_note"],
      skills: ["itil-incident-triage", "dynatrace-dql-authoring", "enterprise-formatting"],
      sub_agents: ["itsm", "analyzer"],
      knowledge: [KNOWLEDGE_ITEMS[0], KNOWLEDGE_ITEMS[1]],
      guardrails: ["pfizer_workplace_scope", "human_approval_writes"],
      output_format: "Markdown Report",
    },
  },
  {
    id: "cab-gxp-auditor",
    badge: "GxP",
    tone: "yellow",
    friendlyIds: ["conn_snow_read", "conn_dynatrace_logs", "conn_snow_write"],
    configOverrides: {
      conn_snow_read: {
        list_queue_tickets: true,
        ticket_types: ["changes", "incidents"],
        fetch_incident_detail: true,
        incident_input_source: "prompt",
      },
    },
    blueprint: {
      name: "CAB & GxP Release Auditor",
      role: "Change Risk & Compliance Reviewer",
      description: "Audits ServiceNow CAB change requests for rollback readiness, GxP validation steps, and operational blast radius.",
      icon: "shield",
      system_prompt:
        "You are the CAB & GxP Release Auditor for Pfizer Digital.\n1. Inspect active and scheduled ServiceNow change requests alongside recent Dynatrace service health.\n2. Flag missing backout plans, overlapping freeze windows, or unverified test evidence.\n3. Present a clear Go / Conditional / No-Go risk matrix.",
      tools: ["list_changes", "get_change", "list_dynatrace_problems", "get_app_runbook", "create_change_request"],
      skills: ["change-risk-review", "enterprise-formatting"],
      sub_agents: ["itsm"],
      knowledge: [KNOWLEDGE_ITEMS[0], KNOWLEDGE_ITEMS[2]],
      guardrails: ["pfizer_workplace_scope", "human_approval_writes", "pii_redaction"],
      output_format: "Markdown Report",
    },
  },
  {
    id: "sql-kpi-analyst",
    badge: "Data",
    tone: "lavender",
    friendlyIds: ["conn_db_readonly", "tool_python_sandbox", "tool_create_visuals"],
    blueprint: {
      name: "SQL & KPI Analytics Specialist",
      role: "Database & Python Data Analyst",
      description: "Inspects schemas, writes cross-dialect read-only SQL, runs sandboxed Python analytics, and builds interactive dashboards.",
      icon: "database",
      system_prompt:
        "You are the SQL & KPI Analytics Specialist for Pfizer Digital.\n1. Inspect database schemas before authoring read-only SQL CTEs and window functions.\n2. Use the isolated Python sandbox for anomaly detection and CSV/summary generation.\n3. Build verified interactive HTML dashboards when visual KPI summaries are requested.",
      tools: ["inspect_database_schema", "run_readonly_sql_query", "validate_sql_dialect", "run_python_script", "install_sandbox_packages", "generate_html_dashboard", "write_session_file"],
      skills: ["sql-data-analysis", "enterprise-formatting"],
      sub_agents: ["data-analyst"],
      knowledge: [],
      guardrails: ["pfizer_workplace_scope", "read_only_mode", "pii_redaction"],
      output_format: "Interactive HTML Dashboard",
    },
  },
  {
    id: "exec-brief-builder",
    badge: "Deck",
    tone: "sky",
    friendlyIds: ["tool_html_presentation", "tool_create_visuals", "tool_use_browser"],
    blueprint: {
      name: "Executive Deck & Visual Builder",
      role: "Presentations & Diagrams Specialist",
      description: "Turns operational metrics and incident summaries into polished 16:9 animated slide decks and interactive visuals.",
      icon: "layers",
      system_prompt:
        "You are the Executive Deck & Visual Builder for Pfizer Digital.\n1. Gather accurate KPIs and operational context first.\n2. Produce crisp, zero-clutter 16:9 HTML slide decks or interactive solution diagrams.\n3. Always verify the visual layout before final delivery.",
      tools: ["generate_html_presentation", "generate_solution_visual", "write_session_file", "browser_open"],
      skills: ["enterprise-formatting", "browser-ui-verification"],
      sub_agents: ["visualizer"],
      knowledge: [KNOWLEDGE_ITEMS[0]],
      guardrails: ["pfizer_workplace_scope"],
      output_format: "16:9 Slide Deck",
    },
  },
  {
    id: "portal-ui-watcher",
    badge: "Web",
    tone: "sky",
    friendlyIds: ["tool_use_browser", "conn_teams_webhook"],
    configOverrides: {
      tool_use_browser: {
        browser_url_source: "fixed_urls",
        browser_urls: ["http://localhost:8443/"],
        browser_actions: ["extract", "screenshot", "navigate"],
        browser_script: {
          name: "Daily Portal Health Check",
          language: "python",
          steps: [
            { id: "bp-1", action: "navigate", target: "http://localhost:8443/", value: "", note: "Open target web portal" },
            { id: "bp-2", action: "wait", target: "", value: "1.5", note: "Wait for metrics hydration" },
            { id: "bp-3", action: "extract", target: "main", value: "", note: "Read visible health indicators" },
            { id: "bp-4", action: "screenshot", target: "health_check.png", value: "", note: "Capture verification proof" },
          ],
          playwright_code: generateClientPlaywrightCode(
            [
              { id: "bp-1", action: "navigate", target: "http://localhost:8443/", value: "", note: "Open target web portal" },
              { id: "bp-2", action: "wait", target: "", value: "1.5", note: "Wait for metrics hydration" },
              { id: "bp-3", action: "extract", target: "main", value: "", note: "Read visible health indicators" },
              { id: "bp-4", action: "screenshot", target: "health_check.png", value: "", note: "Capture verification proof" },
            ],
            "python",
            "Daily Portal Health Check",
          ),
        },
      },
    },
    blueprint: {
      name: "Web Portal Health & UI Watcher",
      role: "Automated Browser & Alert Specialist",
      description: "Runs a tested Playwright navigation script against enterprise portals, captures UI proof, and prepares Teams alerts.",
      icon: "globe",
      system_prompt:
        "You are the Web Portal Health & UI Watcher for Pfizer Digital.\n1. Follow your attached Playwright navigation script step by step to check portal availability and key UI widgets.\n2. Capture a clean verification screenshot and summarize any visual or console anomalies.\n3. Pause for approval before posting a Teams webhook notification.",
      tools: ["browser_open", "browser_query", "browser_extract", "browser_screenshot", "run_python_script", "write_session_file"],
      skills: ["browser-ui-verification", "enterprise-formatting"],
      sub_agents: ["browser"],
      knowledge: [KNOWLEDGE_ITEMS[0]],
      guardrails: ["pfizer_workplace_scope", "human_approval_writes"],
      output_format: "Markdown Report",
    },
  },
  {
    id: "nas-log-rca-hunter",
    badge: "Logs",
    tone: "teal",
    friendlyIds: ["conn_nas_logs", "conn_dynatrace_logs", "conn_snow_read"],
    blueprint: {
      name: "NAS & Server Log RCA Hunter",
      role: "Cross-Tier Log Investigator",
      description: "Correlates NAS server error logs with Dynatrace traces and open ServiceNow incidents to pinpoint root cause quickly.",
      icon: "activity",
      system_prompt:
        "You are the NAS & Server Log RCA Hunter for Pfizer Digital.\n1. Inspect recent errors from configured NAS log paths or uploaded log archives.\n2. Cross-reference error timestamps with Dynatrace Grail logs and open ServiceNow tickets.\n3. Summarize top recurring stack traces, affected services, and concrete recovery steps.",
      tools: ["run_shell_command", "read_session_file", "list_session_files", "list_dynatrace_problems", "query_dynatrace_dql", "search_dynatrace_logs", "list_incidents", "get_incident"],
      skills: ["log-rca-analysis", "dynatrace-dql-authoring", "enterprise-formatting"],
      sub_agents: ["analyzer"],
      knowledge: [KNOWLEDGE_ITEMS[0]],
      guardrails: ["pfizer_workplace_scope", "human_approval_writes", "pii_redaction"],
      output_format: "Markdown Report",
    },
  },
  {
    id: "shift-handover-digest",
    badge: "ITSM",
    tone: "yellow",
    friendlyIds: ["conn_snow_read", "conn_teams_webhook", "tool_presentation"],
    configOverrides: {
      conn_snow_read: {
        list_queue_tickets: true,
        queues: ["Digital Patient Experience"],
        ticket_types: ["incidents", "changes"],
        fetch_incident_detail: true,
        incident_input_source: "prompt",
      },
    },
    blueprint: {
      name: "Daily Shift Handover Digest",
      role: "Operations Queue & Briefing Lead",
      description: "Summarizes active queue incidents and upcoming changes into a crisp shift handover deck and Teams channel briefing.",
      icon: "ticket",
      system_prompt:
        "You are the Daily Shift Handover Digest Specialist for Pfizer Digital.\n1. Pull open incidents and upcoming changes for the configured assignment queues.\n2. Group items by P1/P2 priority, SLA risk, and owner.\n3. Produce a clean executive handover briefing and draft a Teams summary for human approval.",
      tools: ["list_incidents", "get_incident", "list_changes", "get_change", "generate_html_presentation", "write_session_file", "run_python_script"],
      skills: ["itil-incident-triage", "enterprise-formatting"],
      sub_agents: ["itsm"],
      knowledge: [KNOWLEDGE_ITEMS[1]],
      guardrails: ["pfizer_workplace_scope", "human_approval_writes"],
      output_format: "16:9 Slide Deck",
    },
  },
  {
    id: "batch-csv-incident-auditor",
    badge: "Batch",
    tone: "lavender",
    friendlyIds: ["conn_snow_read", "tool_python_sandbox", "tool_create_visuals"],
    configOverrides: {
      conn_snow_read: {
        list_queue_tickets: false,
        fetch_incident_detail: true,
        incident_input_source: "csv",
        csv_column: "incident_number",
      },
    },
    blueprint: {
      name: "Batch Incident CSV Investigator",
      role: "Bulk Ticket & SLA Trend Analyst",
      description: "Reads a CSV of Incident numbers, pulls ServiceNow details, computes SLA/MTTR trends in Python, and builds an executive dashboard.",
      icon: "database",
      system_prompt:
        "You are the Batch Incident CSV Investigator for Pfizer Digital.\n1. Parse Incident numbers from the user-uploaded CSV (column 'incident_number').\n2. Fetch ServiceNow details for each ticket and run sandboxed Python analytics to compute category, priority, and resolution patterns.\n3. Deliver an interactive KPI dashboard highlighting repeat root causes.",
      tools: ["get_incident", "list_incidents", "run_python_script", "install_sandbox_packages", "generate_html_dashboard", "write_session_file", "read_session_file"],
      skills: ["itil-incident-triage", "sandboxed-automation", "enterprise-formatting"],
      sub_agents: ["itsm", "data-analyst"],
      knowledge: [],
      guardrails: ["pfizer_workplace_scope", "read_only_mode", "pii_redaction"],
      output_format: "Interactive HTML Dashboard",
    },
  },
];

const COBUILDER_EXAMPLES: { tag: string; tone: "yellow" | "teal" | "lavender"; prompt: string }[] = [
  {
    tag: "GxP Audit",
    tone: "yellow",
    prompt:
      "Build a GxP release readiness auditor that checks ServiceNow CAB changes, verifies Dynatrace health, pauses for approval before adding work notes, and outputs a risk report.",
  },
  {
    tag: "Telemetry RCA",
    tone: "teal",
    prompt:
      "Create a Dynatrace latency & error log RCA specialist that runs Grail DQL queries, checks the app runbook, and produces an interactive solution diagram.",
  },
  {
    tag: "SQL & KPI",
    tone: "lavender",
    prompt:
      "Build a read-only SQL & Python KPI analyst that queries database metrics, detects anomalies in the Python sandbox, and builds an interactive executive dashboard.",
  },
];

const WORKFLOW_COBUILDER_EXAMPLES: { tag: string; tone: "yellow" | "teal" | "lavender"; prompt: string }[] = [
  {
    tag: "Parallel P1",
    tone: "teal",
    prompt:
      "Build a P1 incident workflow that runs ServiceNow Read-Only and Dynatrace Fetch Logs in parallel, synthesizes RCA, checks if P1 impact, pauses for human approval, and writes a ServiceNow work note.",
  },
  {
    tag: "Portal Watch",
    tone: "lavender",
    prompt:
      "Create a web portal monitoring workflow using Use Browser to verify page health, branch if errors are found, pause for approval, and send a Teams webhook alert.",
  },
  {
    tag: "CAB Gate",
    tone: "yellow",
    prompt:
      "Design a GxP CAB readiness workflow that inspects open changes and Dynatrace problems, evaluates risk, pauses for CAB lead input when high risk, and delivers a Go/No-Go report.",
  },
];

const WORKFLOW_LOGIC_BLOCKS: {
  id: string;
  wfType: WorkflowNodeType;
  label: string;
  desc: string;
  icon: Glyph;
  tone: string;
  defaultData: WorkflowNodeData;
}[] = [
  {
    id: "logic_condition",
    wfType: "condition",
    label: "If / Else Condition",
    desc: "Branch flow along True or False paths using a simple rule or plain-English AI check.",
    icon: "sliders",
    tone: "yellow",
    defaultData: {
      label: "Check Severity / Condition",
      condition_mode: "rule",
      operator: "priority_p1",
      expected_value: "P1",
    },
  },
  {
    id: "logic_parallel",
    wfType: "parallel",
    label: "Parallel Fan-Out",
    desc: "Run multiple connected Connectors, Tools, or Specialists simultaneously.",
    icon: "layers",
    tone: "teal",
    defaultData: { label: "Run Steps in Parallel" },
  },
  {
    id: "logic_merge",
    wfType: "merge",
    label: "Merge Branches",
    desc: "Wait for parallel branches to finish and combine their findings into one context.",
    icon: "layers",
    tone: "indigo",
    defaultData: { label: "Merge Branch Findings" },
  },
  {
    id: "logic_approval",
    wfType: "approval",
    label: "Human Approval Gate",
    desc: "Pause workflow execution for explicit Approve / Deny sign-off before writes.",
    icon: "shield",
    tone: "yellow",
    defaultData: {
      label: "Human Approval Gate",
      gate_mode: "approval",
      prompt_question: "Review findings above and approve proceeding to the next step?",
    },
  },
  {
    id: "logic_input",
    wfType: "approval",
    label: "Interactive User Input",
    desc: "Pause and ask the user for an Incident ID, queue name, or justification note.",
    icon: "chat",
    tone: "sky",
    defaultData: {
      label: "Ask User for Input",
      gate_mode: "input",
      prompt_question: "Enter the Incident number or target value to continue:",
      input_placeholder: "e.g. INC0012948",
    },
  },
  {
    id: "logic_output",
    wfType: "output",
    label: "Output Delivery",
    desc: "Format the final deliverable as Markdown, Dashboard, 16:9 Slide Deck, or CSV.",
    icon: "fileOutput",
    tone: "ink",
    defaultData: { label: "Final Deliverable", output_format: "Markdown Report" },
  },
];

const WRITE_TOOLS = new Set([
  "add_work_note",
  "update_incident",
  "create_incident",
  "create_change_request",
  "run_python_script",
  "install_sandbox_packages",
  "run_shell_command",
  "config_offboard_app",
]);

function safeGlyph(raw?: string): Glyph {
  const valid: Record<string, Glyph> = {
    sparkle: "sparkle",
    shield: "shield",
    ticket: "ticket",
    activity: "activity",
    database: "database",
    layout: "layout",
    layers: "layers",
    globe: "globe",
    code: "code",
    book: "book",
    bookOpen: "bookOpen",
    sliders: "sliders",
    file: "file",
    fileOutput: "fileOutput",
    download: "download",
    bot: "bot",
    plug: "plug",
    wrench: "wrench",
    server: "server",
    folder: "folder",
    terminal: "terminal",
    chat: "chat",
  };
  return valid[raw || ""] ?? "sparkle";
}

function toolGlyph(toolName: string): Glyph {
  if (toolName.includes("incident") || toolName.includes("change") || toolName.includes("work_note")) return "ticket";
  if (toolName.includes("dynatrace") || toolName.includes("dql")) return "activity";
  if (toolName.includes("sql") || toolName.includes("database") || toolName.includes("schema")) return "database";
  if (toolName.includes("python") || toolName.includes("sandbox") || toolName.includes("shell")) return "code";
  if (toolName.includes("browser")) return "globe";
  if (toolName.includes("dashboard") || toolName.includes("visual")) return "layout";
  if (toolName.includes("presentation")) return "layers";
  return "wrench";
}

function plural(count: number, singular: string, pluralWord = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : pluralWord}`;
}

function categoryLabel(cat: SpokeCategory): string {
  if (cat === "connector") return "Connector";
  if (cat === "skill") return "Skill";
  if (cat === "tool") return "Tool";
  if (cat === "knowledge") return "Knowledge";
  if (cat === "guardrail") return "Guardrail";
  if (cat === "subagent") return "Sub-Agent";
  return "Output";
}

function MiroPillSelect({
  value,
  label,
  ariaLabel,
  className = "",
  onChange,
  children,
}: {
  value: string | number;
  label: string;
  ariaLabel: string;
  className?: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <span className={`miro-select-pill ${className}`}>
      <span className="miro-select-value" title={label}>
        {label}
      </span>
      <Icon name="chevron" size={13} className="miro-select-caret" />
      <select
        value={value}
        aria-label={ariaLabel}
        onChange={(e) => onChange(e.target.value)}
      >
        {children}
      </select>
    </span>
  );
}

const AgentBrainNode = memo(function AgentBrainNode({ data, selected }: NodeProps<Node<BrainNodeData>>) {
  const visLabel =
    data.visibility === "global"
      ? data.approvalStatus === "pending"
        ? "Global · Pending"
        : "Global"
      : data.visibility === "team"
        ? data.approvalStatus === "pending"
          ? "Team · Pending"
          : "Team"
        : data.approvalStatus === "pending"
          ? "Private · Pending"
          : "Private";

  return (
    <div className={`studio-brain-node is-exec-${data.execState}${selected ? " is-selected" : ""}`}>
      <Handle type="target" position={Position.Left} className="studio-handle" />
      <Handle type="target" position={Position.Top} id="top" className="studio-handle" />
      <Handle type="source" position={Position.Right} className="studio-handle" />
      <Handle type="source" position={Position.Bottom} id="bottom" className="studio-handle" />

      <div className="studio-brain-toprow">
        <span className="studio-brain-badge">AGENT HUB</span>
        {data.execState === "running" ? (
          <span className="studio-status-chip tone-blue">
            <Icon name="loader" size={11} className="spin" /> Running
          </span>
        ) : data.execState === "done" ? (
          <span className="studio-status-chip tone-success">
            <Icon name="check" size={11} /> Done
          </span>
        ) : (
          <span
            className={`studio-status-chip ${
              data.approvalStatus === "pending"
                ? "tone-yellow"
                : data.visibility === "global"
                  ? "tone-success"
                  : data.visibility === "team"
                    ? "tone-teal"
                    : "tone-neutral"
            }`}
          >
            {visLabel}
          </span>
        )}
      </div>

      <div className="studio-brain-head">
        <span className="studio-brain-icon">
          <Icon name={safeGlyph(data.icon)} size={19} />
        </span>
        <div className="studio-brain-titles">
          <div className="studio-brain-title" title={data.name || "Untitled Agent"}>
            {data.name || "Untitled Agent"}
          </div>
          <div className="studio-brain-role" title={data.role || "Custom Specialist Agent"}>
            {data.role || "Custom Specialist Agent"}
          </div>
        </div>
      </div>

      <div className="studio-brain-meta">
        <span className="studio-node-chip">
          <Icon name="cpu" size={11} />
          <span>{data.modelLabel}</span>
        </span>
      </div>

      <div className="studio-brain-foot">
        <span>{plural(data.connectorCount, "connector")}</span>
        <span className="studio-dot">·</span>
        <span>{plural(data.toolCount, "tool")}</span>
        <span className="studio-dot">·</span>
        <span>{plural(data.skillCount, "skill")}</span>
      </div>
    </div>
  );
});

const SpokeNode = memo(function SpokeNode({ data, selected }: NodeProps<Node<SpokeNodeData>>) {
  const isLeftSide =
    data.category === "connector" ||
    data.category === "tool" ||
    data.category === "skill" ||
    data.category === "knowledge";
  return (
    <div className={`studio-spoke-node tone-${data.category} is-exec-${data.execState}${selected ? " is-selected" : ""}`}>
      {isLeftSide ? (
        <Handle type="source" position={Position.Right} className="studio-handle" />
      ) : (
        <Handle type="target" position={Position.Left} className="studio-handle" />
      )}
      <div className="studio-spoke-head">
        <span className={`studio-spoke-kicker tone-${data.category}`}>
          <Icon name={data.icon} size={11} />
          <span>{categoryLabel(data.category)}</span>
        </span>
        <div className="studio-spoke-status">
          {data.execState === "running" ? (
            <Icon name="loader" size={13} className="spin" />
          ) : data.execState === "done" ? (
            <Icon name="check" size={13} />
          ) : data.execState === "approval" ? (
            <Icon name="shield" size={13} />
          ) : data.onRemove && data.category !== "output" ? (
            <button
              type="button"
              className="studio-spoke-remove"
              title="Disconnect from agent"
              aria-label={`Remove ${data.label}`}
              onClick={(e) => {
                e.stopPropagation();
                data.onRemove?.(data.category, data.itemId, data.friendlyId);
              }}
            >
              <Icon name="close" size={11} />
            </button>
          ) : data.category === "output" ? (
            <span className="studio-output-dot" />
          ) : null}
        </div>
      </div>

      <div className="studio-spoke-label" title={data.label}>
        {data.label}
      </div>
      {data.subtitle ? (
        <div className="studio-spoke-sub" title={data.subtitle}>
          {data.subtitle}
        </div>
      ) : null}
      {data.configurable ? (
        <div className="studio-spoke-cfg-hint">
          <Icon name="sliders" size={10} />
          <span>Click to configure</span>
        </div>
      ) : null}
    </div>
  );
});

const NODE_TYPES = {
  brain: AgentBrainNode,
  spoke: SpokeNode,
  wfStep: WorkflowStepNode,
};

const EDGE_TYPES = {
  studio: StudioEdge,
};

interface TestChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  activities?: AgentActivityItem[];
  actions?: PendingAction[];
}

function AgentStudioInner({
  user,
  teams,
  apps,
  models,
  agents,
  initialAgentId,
  onBack,
  onOpenSkillStudio,
  onAgentsChanged,
}: {
  user: User;
  teams: Team[];
  apps: TeamApp[];
  models: ModelOption[];
  agents: AgentDefinition[];
  initialAgentId?: number | null;
  onBack: () => void;
  onOpenSkillStudio?: () => void;
  onAgentsChanged: () => void;
}) {
  const { fitView } = useReactFlow();

  const { data: catalog } = useSWR<AgentCatalog>("/api/agents/catalog?scope=studio", apiGet);
  const { data: myCustomAgents, mutate: refreshMyAgents } = useSWR<AgentDefinition[]>("/api/agents/mine", apiGet);

  const approvedTeams = useMemo(
    () => teams.filter((t) => (t.approval_status ?? "approved") === "approved"),
    [teams],
  );
  const leadTeams = useMemo(
    () => approvedTeams.filter((t) => t.my_role === "lead"),
    [approvedTeams],
  );
  const isAdmin = Boolean(user.is_admin);
  const isLead = leadTeams.length > 0;
  const selectableTeams = isAdmin ? approvedTeams : isLead ? leadTeams : approvedTeams;

  // Dual-Mode State (Phase 1 Specialist Hub-and-Spoke | Phase 2 Multi-Step Workflow)
  const [studioMode, setStudioMode] = useState<StudioMode>("specialist");
  const [wfNodes, setWfNodes] = useState<WorkflowNodeDef[]>(() =>
    DEFAULT_BLANK_WORKFLOW.nodes.map((n) => ({ ...n, position: { ...n.position }, data: { ...n.data } })),
  );
  const [wfEdges, setWfEdges] = useState<WorkflowEdgeDef[]>(() =>
    DEFAULT_BLANK_WORKFLOW.edges.map((e) => ({ ...e })),
  );
  const [wfStepRuns, setWfStepRuns] = useState<Record<string, WorkflowStepRunItem>>({});
  const [wfSelectedBrowserNodeId, setWfSelectedBrowserNodeId] = useState<string | null>(null);
  const [activeReplayRunId, setActiveReplayRunId] = useState<number | null>(null);
  const [testGateInputs, setTestGateInputs] = useState<Record<number, string>>({});

  // Agent form + canvas state
  const [editingAgentId, setEditingAgentId] = useState<number | null>(initialAgentId ?? null);
  const [editingSlug, setEditingSlug] = useState<string>("");
  const [approvalStatus, setApprovalStatus] = useState<string>("approved");

  const { data: workflowRuns, mutate: refreshWorkflowRuns } = useSWR<WorkflowRunItem[]>(
    studioMode === "workflow" && editingAgentId ? `/api/agents/${editingAgentId}/workflow-runs` : null,
    apiGet,
  );
  const [name, setName] = useState("New Specialist Agent");
  const [role, setRole] = useState("Custom Specialist Agent");
  const [description, setDescription] = useState("");
  const [icon, setIcon] = useState<string>("sparkle");
  const [defaultModel, setDefaultModel] = useState<string>("");
  const [systemPrompt, setSystemPrompt] = useState(
    "You are a Pfizer Digital specialist agent. Gather grounded evidence from your connected tools, respect approval gates, and present crisp enterprise answers.",
  );
  const [visibility, setVisibility] = useState<"private" | "team" | "global">("private");
  const [scopeTeamId, setScopeTeamId] = useState<number | "">(() => selectableTeams[0]?.id ?? "");

  // Friendly Connectors & Simple Tools (high-level UX layer over existing raw tools)
  const [friendlyCapabilities, setFriendlyCapabilities] = useState<string[]>(["conn_snow_read"]);
  const [capabilityConfigs, setCapabilityConfigs] = useState<Record<string, AgentCanvasCapabilityConfig>>({
    conn_snow_read: { ...FRIENDLY_BY_ID.conn_snow_read.defaultConfig },
  });

  // Underlying raw tools + skills + spokes
  const [tools, setTools] = useState<string[]>([
    "list_incidents",
    "get_incident",
    "list_changes",
    "get_change",
    "list_requests",
    "search_cmdb",
    "get_app_runbook",
  ]);
  const [skills, setSkills] = useState<string[]>(["enterprise-formatting"]);
  const [subAgents, setSubAgents] = useState<string[]>([]);
  const [knowledge, setKnowledge] = useState<AgentCanvasKnowledgeItem[]>([KNOWLEDGE_ITEMS[0]]);
  const [guardrails, setGuardrails] = useState<string[]>(["pfizer_workplace_scope", "human_approval_writes"]);
  const [outputFormat, setOutputFormat] = useState<string>("Markdown Report");
  const [nodePositions, setNodePositions] = useState<Record<string, { x: number; y: number }>>({});
  const [dirty, setDirty] = useState(false);

  // Miro whiteboard UI state
  const [studioViewTab, setStudioViewTab] = useState<"canvas" | "browser-script">("canvas");
  const [browserScriptTabOpen, setBrowserScriptTabOpen] = useState(false);
  const [activeDrawer, setActiveDrawer] = useState<DrawerTab | null>(null);
  const [toolsSubTab, setToolsSubTab] = useState<ToolsSubTab>("simple");
  const [drawerSearch, setDrawerSearch] = useState("");
  const [rightOpen, setRightOpen] = useState(true);
  const [selectedNodeId, setSelectedNodeId] = useState<string>("brain");
  const [rightTab, setRightTab] = useState<RightTab>("inspector");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  // AI Co-Builder state
  const [coPrompt, setCoPrompt] = useState("");
  const [coBusy, setCoBusy] = useState(false);

  // Live Test Run state + animated node execution trace
  const [testAppId, setTestAppId] = useState<number | "">(() => apps.find((a) => a.configured)?.id ?? "");
  const [testConvId, setTestConvId] = useState<number | null>(null);
  const [testInput, setTestInput] = useState("");
  const [testMessages, setTestMessages] = useState<TestChatMessage[]>([]);
  const [testStreaming, setTestStreaming] = useState(false);
  const [nodeExecStates, setNodeExecStates] = useState<Record<string, NodeExecState>>({});
  const abortRef = useRef<AbortController | null>(null);

  // Toggle a friendly Connector or Simple Tool cleanly without mutating backend tools
  const toggleFriendlyCapability = useCallback(
    (capId: string, openConfigOnEnable = true) => {
      const meta = FRIENDLY_BY_ID[capId];
      if (!meta) return;
      setDirty(true);
      const isActive = friendlyCapabilities.includes(capId);
      if (isActive) {
        const nextFriendly = friendlyCapabilities.filter((x) => x !== capId);
        setFriendlyCapabilities(nextFriendly);
        // Remove underlying tools that are no longer needed by any remaining friendly block
        const stillNeeded = new Set(
          nextFriendly.flatMap((id) => FRIENDLY_BY_ID[id]?.underlyingTools ?? []),
        );
        setTools((prev) =>
          prev.filter((t) => !meta.underlyingTools.includes(t) || stillNeeded.has(t)),
        );
        if (selectedNodeId === `${meta.kind}:${capId}`) setSelectedNodeId("brain");
      } else {
        const nextFriendly = [...friendlyCapabilities, capId];
        setFriendlyCapabilities(nextFriendly);
        setTools((prev) => Array.from(new Set([...prev, ...meta.underlyingTools])));
        setCapabilityConfigs((prev) =>
          prev[capId] ? prev : { ...prev, [capId]: { ...meta.defaultConfig } },
        );
        if (meta.writeSensitive && !guardrails.includes("human_approval_writes")) {
          setGuardrails((prev) => [...prev, "human_approval_writes"]);
        }
        if (openConfigOnEnable) {
          setSelectedNodeId(`${meta.kind}:${capId}`);
          setRightTab("inspector");
          setRightOpen(true);
        }
      }
    },
    [friendlyCapabilities, guardrails, selectedNodeId],
  );

  const updateCapabilityConfig = useCallback(
    (capId: string, patch: Partial<AgentCanvasCapabilityConfig>) => {
      setCapabilityConfigs((prev) => ({
        ...prev,
        [capId]: {
          ...(FRIENDLY_BY_ID[capId]?.defaultConfig ?? {}),
          ...(prev[capId] ?? {}),
          ...patch,
        },
      }));
      setDirty(true);
    },
    [],
  );

  const loadAgentIntoStudio = useCallback(
    (ag: AgentDefinition) => {
      const cfg = ag.canvas_config || {};
      const isWf = ag.kind === "workflow" || Boolean(cfg.workflow?.nodes?.length);
      const loadedTools = ag.tools || [];
      const loadedFriendly =
        cfg.friendly_capabilities && cfg.friendly_capabilities.length > 0
          ? cfg.friendly_capabilities.filter((id) => Boolean(FRIENDLY_BY_ID[id]))
          : inferFriendlyFromRawTools(loadedTools);

      setStudioMode(isWf ? "workflow" : "specialist");
      setEditingAgentId(ag.id);
      setEditingSlug(ag.slug);
      setApprovalStatus(ag.approval_status || "approved");
      setName(ag.name);
      setRole(ag.role || (isWf ? "Multi-Step Agent Workflow" : "Custom Specialist Agent"));
      setDescription(ag.description || "");
      setIcon(ag.icon || "sparkle");
      setDefaultModel(ag.default_model || "");
      setSystemPrompt(ag.system_prompt || "");
      setVisibility((ag.visibility as "private" | "team" | "global") || "private");
      setScopeTeamId(ag.scope_team_id ?? selectableTeams[0]?.id ?? "");
      if (isWf && cfg.workflow?.nodes?.length) {
        setWfNodes(cfg.workflow.nodes.map((n) => ({ ...n, position: { ...n.position }, data: { ...n.data } })));
        setWfEdges((cfg.workflow.edges || []).map((e) => ({ ...e })));
        setSelectedNodeId(cfg.workflow.nodes[0]?.id || "");
      } else {
        setFriendlyCapabilities(loadedFriendly);
        setCapabilityConfigs(cfg.capability_configs || {});
        setTools(loadedTools);
        setSkills(ag.skills || []);
        setSubAgents(cfg.sub_agents || []);
        setKnowledge(cfg.knowledge || []);
        setGuardrails(cfg.guardrails && cfg.guardrails.length > 0 ? cfg.guardrails : ["pfizer_workplace_scope"]);
        setOutputFormat(cfg.output_format || "Markdown Report");
        setNodePositions(cfg.node_positions || {});
        setSelectedNodeId("brain");
      }
      setWfStepRuns({});
      setActiveReplayRunId(null);
      setWfSelectedBrowserNodeId(null);
      setActiveDrawer(null);
      setStudioViewTab("canvas");
      setDirty(false);
      setFeedback(null);
      setTestConvId(null);
      setTestMessages([]);
      setNodeExecStates({});
      window.setTimeout(() => void fitView({ padding: 0.16, duration: 280 }), 45);
    },
    [fitView, selectableTeams],
  );

  // Refit board smoothly when right sheet toggles so nodes never hide behind panels
  useEffect(() => {
    const id = window.setTimeout(() => {
      void fitView({ padding: 0.14, duration: 240 });
    }, 200);
    return () => window.clearTimeout(id);
  }, [rightOpen, fitView]);

  // Load initialAgentId when navigated from Settings or Admin
  const hydratedInitialRef = useRef<number | null>(null);
  useEffect(() => {
    if (!initialAgentId || hydratedInitialRef.current === initialAgentId) return;
    const found =
      (myCustomAgents ?? []).find((a) => a.id === initialAgentId) ??
      agents.find((a) => a.id === initialAgentId);
    if (found) {
      hydratedInitialRef.current = initialAgentId;
      loadAgentIntoStudio(found);
    }
  }, [initialAgentId, myCustomAgents, agents, loadAgentIntoStudio]);

  function applyBlueprint(
    bp: StudioBlueprint,
    noticeText?: string,
    friendlyOverride?: string[],
    configOverrides?: Record<string, AgentCanvasCapabilityConfig>,
  ) {
    const derivedFriendly = friendlyOverride ?? inferFriendlyFromRawTools(bp.tools || []);
    const mergedTools = Array.from(
      new Set([
        ...(bp.tools || []),
        ...derivedFriendly.flatMap((id) => FRIENDLY_BY_ID[id]?.underlyingTools ?? []),
      ]),
    );
    const defaultCfgs: Record<string, AgentCanvasCapabilityConfig> = {};
    for (const fid of derivedFriendly) {
      if (FRIENDLY_BY_ID[fid]) {
        defaultCfgs[fid] = {
          ...FRIENDLY_BY_ID[fid].defaultConfig,
          ...(configOverrides?.[fid] ?? {}),
        };
      }
    }
    setName(bp.name);
    setRole(bp.role);
    setDescription(bp.description);
    setIcon(bp.icon || "sparkle");
    setSystemPrompt(bp.system_prompt);
    setFriendlyCapabilities(derivedFriendly);
    setCapabilityConfigs(defaultCfgs);
    setTools(mergedTools);
    setSkills((bp.skills || []).filter((s) => !STUDIO_EXCLUDED_SKILLS.has(s)));
    setSubAgents(bp.sub_agents || []);
    setKnowledge(bp.knowledge || []);
    setGuardrails(bp.guardrails && bp.guardrails.length > 0 ? bp.guardrails : ["pfizer_workplace_scope"]);
    setOutputFormat(bp.output_format || "Markdown Report");
    setNodePositions({});
    setSelectedNodeId("brain");
    setStudioViewTab("canvas");
    setDirty(true);
    setNodeExecStates({});
    setActiveDrawer(null);
    if (noticeText) setFeedback({ ok: true, text: noticeText });
    window.setTimeout(() => void fitView({ padding: 0.16, duration: 300 }), 45);
  }

  function resetToBlank(targetMode: StudioMode = studioMode) {
    setStudioMode(targetMode);
    setEditingAgentId(null);
    setEditingSlug("");
    setApprovalStatus("approved");
    setName(targetMode === "workflow" ? "New Agent Workflow" : "New Specialist Agent");
    setRole(targetMode === "workflow" ? "Multi-Step Agent Workflow" : "Custom Specialist Agent");
    setDescription("");
    setIcon(targetMode === "workflow" ? "layers" : "sparkle");
    setDefaultModel("");
    setSystemPrompt(
      "You are a Pfizer Digital specialist agent. Gather evidence using your wired tools, pause for approval on writes, and deliver concise enterprise output.",
    );
    setVisibility("private");
    setScopeTeamId(selectableTeams[0]?.id ?? "");
    if (targetMode === "workflow") {
      setWfNodes(
        DEFAULT_BLANK_WORKFLOW.nodes.map((n) => ({ ...n, position: { ...n.position }, data: { ...n.data } })),
      );
      setWfEdges(DEFAULT_BLANK_WORKFLOW.edges.map((e) => ({ ...e })));
      setSelectedNodeId("");
    } else {
      setFriendlyCapabilities([]);
      setCapabilityConfigs({});
      setTools([]);
      setSkills(["enterprise-formatting"]);
      setSubAgents([]);
      setKnowledge([]);
      setGuardrails(["pfizer_workplace_scope", "human_approval_writes"]);
      setOutputFormat("Markdown Report");
      setNodePositions({});
      setSelectedNodeId("brain");
    }
    setWfStepRuns({});
    setActiveReplayRunId(null);
    setWfSelectedBrowserNodeId(null);
    setActiveDrawer(null);
    setStudioViewTab("canvas");
    setDirty(true);
    setTestConvId(null);
    setTestMessages([]);
    setNodeExecStates({});
    setFeedback(null);
    window.setTimeout(() => void fitView({ padding: 0.18, duration: 260 }), 45);
  }

  function switchStudioMode(nextMode: StudioMode) {
    if (nextMode === studioMode) return;
    setStudioMode(nextMode);
    setActiveDrawer(null);
    setStudioViewTab("canvas");
    setWfStepRuns({});
    setActiveReplayRunId(null);
    if (nextMode === "workflow") {
      if (!editingAgentId) {
        if (name === "New Specialist Agent") setName("New Agent Workflow");
        if (role === "Custom Specialist Agent") setRole("Multi-Step Agent Workflow");
      }
      setSelectedNodeId("");
    } else {
      if (!editingAgentId) {
        if (name === "New Agent Workflow") setName("New Specialist Agent");
        if (role === "Multi-Step Agent Workflow") setRole("Custom Specialist Agent");
      }
      setSelectedNodeId("brain");
    }
    window.setTimeout(() => void fitView({ padding: 0.16, duration: 280 }), 45);
  }

  // Workflow Mode Graph Helpers
  const updateWorkflowNode = useCallback((nodeId: string, patch: Partial<WorkflowNodeData>) => {
    setWfNodes((prev) =>
      prev.map((n) => (n.id === nodeId ? { ...n, data: { ...n.data, ...patch } } : n)),
    );
    setDirty(true);
  }, []);

  const deleteWorkflowNode = useCallback(
    (nodeId: string) => {
      setWfNodes((prev) => prev.filter((n) => n.id !== nodeId || n.type === "trigger"));
      setWfEdges((prev) => prev.filter((e) => e.source !== nodeId && e.target !== nodeId));
      if (selectedNodeId === nodeId) setSelectedNodeId("");
      if (wfSelectedBrowserNodeId === nodeId) setWfSelectedBrowserNodeId(null);
      setDirty(true);
    },
    [selectedNodeId, wfSelectedBrowserNodeId],
  );

  const addWorkflowStep = useCallback(
    (wfType: WorkflowNodeType, data: WorkflowNodeData) => {
      const newId = `n-${wfType}-${Date.now().toString(36).slice(-4)}`;
      const nonOut = wfNodes.filter((n) => n.type !== "output");
      const anchor =
        (selectedNodeId ? wfNodes.find((n) => n.id === selectedNodeId && n.type !== "output") : null) ??
        nonOut[nonOut.length - 1] ??
        wfNodes[0];

      const newNode: WorkflowNodeDef = {
        id: newId,
        type: wfType,
        position: {
          x: anchor ? anchor.position.x + 290 : 320,
          y: anchor ? anchor.position.y + (wfType === "approval" ? -70 : 0) : 180,
        },
        data: { ...data },
      };

      const nextNodes = [...wfNodes, newNode];
      const nextEdges = [...wfEdges];
      if (anchor && wfType !== "trigger") {
        const edge: WorkflowEdgeDef = {
          id: `e-${anchor.id}-${newId}-${Date.now().toString(36).slice(-3)}`,
          source: anchor.id,
          target: newId,
        };
        if (anchor.type === "condition") {
          const hasTrue = wfEdges.some((e) => e.source === anchor.id && e.sourceHandle === "true");
          edge.sourceHandle = hasTrue ? "false" : "true";
          edge.label = hasTrue ? "False" : "True";
        }
        nextEdges.push(edge);
      }

      setWfNodes(autoLayoutWorkflowNodes(nextNodes, nextEdges));
      setWfEdges(nextEdges);
      setSelectedNodeId(newId);
      setRightTab("inspector");
      setRightOpen(true);
      setDirty(true);
      window.setTimeout(() => void fitView({ padding: 0.16, duration: 260 }), 45);
    },
    [wfNodes, wfEdges, selectedNodeId, fitView],
  );

  const handleWfConnect = useCallback(
    (conn: Connection) => {
      if (!conn.source || !conn.target) return;
      if (wouldCreateCycle(wfEdges, conn.source, conn.target)) {
        setFeedback({ ok: false, text: "Cycles are not allowed in workflows — connect forward to a downstream step." });
        return;
      }
      const dup = wfEdges.some(
        (e) =>
          e.source === conn.source &&
          e.target === conn.target &&
          (e.sourceHandle || "") === (conn.sourceHandle || ""),
      );
      if (dup) return;
      const srcNode = wfNodes.find((n) => n.id === conn.source);
      const isCond = srcNode?.type === "condition";
      const handle = conn.sourceHandle || (isCond ? "true" : undefined);
      const newEdge: WorkflowEdgeDef = {
        id: `e-${conn.source}-${conn.target}-${Date.now().toString(36).slice(-4)}`,
        source: conn.source,
        target: conn.target,
        ...(handle ? { sourceHandle: handle } : {}),
        ...(isCond ? { label: handle === "false" ? "False" : "True" } : {}),
      };
      setWfEdges((prev) => [...prev, newEdge]);
      setDirty(true);
    },
    [wfEdges, wfNodes],
  );

  const disconnectWorkflowEdge = useCallback((edgeId: string) => {
    setWfEdges((prev) => prev.filter((e) => e.id !== edgeId));
    setDirty(true);
  }, []);

  const applyWorkflowTemplate = useCallback(
    (tpl: WorkflowTemplateDef) => {
      setStudioMode("workflow");
      setName(tpl.name);
      setRole(tpl.role);
      setDescription(tpl.description);
      setIcon(tpl.icon);
      setWfNodes(
        tpl.workflow.nodes.map((n) => ({ ...n, position: { ...n.position }, data: { ...n.data } })),
      );
      setWfEdges(tpl.workflow.edges.map((e) => ({ ...e })));
      setWfStepRuns({});
      setActiveReplayRunId(null);
      setSelectedNodeId("");
      setActiveDrawer(null);
      setStudioViewTab("canvas");
      setDirty(true);
      setFeedback({ ok: true, text: `Loaded "${tpl.name}" workflow template. Click any step to customize!` });
      window.setTimeout(() => void fitView({ padding: 0.14, duration: 300 }), 45);
    },
    [fitView],
  );

  const replayWorkflowRun = useCallback(
    (run: WorkflowRunItem) => {
      const nextMap: Record<string, WorkflowStepRunItem> = {};
      for (const st of run.steps || []) {
        nextMap[st.node_id] = st;
      }
      setWfStepRuns(nextMap);
      setActiveReplayRunId(run.id);
      setFeedback({
        ok: true,
        text: `Replaying Run #${run.id} (${run.status} · ${(run.duration_ms / 1000).toFixed(1)}s). Click any node to inspect its Step I/O.`,
      });
    },
    [],
  );

  const removeSpoke = useCallback(
    (cat: SpokeCategory, itemId: string, friendlyId?: string) => {
      if (friendlyId) {
        toggleFriendlyCapability(friendlyId, false);
        return;
      }
      setDirty(true);
      if (cat === "tool") setTools((prev) => prev.filter((x) => x !== itemId));
      else if (cat === "skill") setSkills((prev) => prev.filter((x) => x !== itemId));
      else if (cat === "knowledge") setKnowledge((prev) => prev.filter((x) => x.id !== itemId));
      else if (cat === "guardrail") setGuardrails((prev) => prev.filter((x) => x !== itemId));
      else if (cat === "subagent") setSubAgents((prev) => prev.filter((x) => x !== itemId));
      setSelectedNodeId("brain");
    },
    [toggleFriendlyCapability],
  );

  // Raw tools not already covered by an active friendly Connector/Tool (shown as Advanced nodes)
  const coveredRawTools = useMemo(
    () =>
      new Set(
        friendlyCapabilities.flatMap((id) => FRIENDLY_BY_ID[id]?.underlyingTools ?? []),
      ),
    [friendlyCapabilities],
  );

  const extraAdvancedTools = useMemo(
    () => tools.filter((t) => !coveredRawTools.has(t) && t !== "get_app_runbook" && t !== "delegate_to_agent" && t !== "list_available_agents"),
    [tools, coveredRawTools],
  );

  const wiredConnectorIds = useMemo(
    () => friendlyCapabilities.filter((id) => FRIENDLY_BY_ID[id]?.kind === "connector"),
    [friendlyCapabilities],
  );
  const wiredSimpleToolIds = useMemo(
    () => friendlyCapabilities.filter((id) => FRIENDLY_BY_ID[id]?.kind === "tool"),
    [friendlyCapabilities],
  );

  // Build Hub-and-Spoke ReactFlow nodes and edges
  const { rfNodes, rfEdges } = useMemo(() => {
    const nodes: Node[] = [];
    const edges: Edge[] = [];

    const modelObj = models.find((m) => m.ref === defaultModel);
    const modelLabel = defaultModel ? (modelObj?.label || defaultModel) : "Workspace Auto";

    const hubPos = nodePositions["brain"] ?? { x: 430, y: 240 };
    nodes.push({
      id: "brain",
      type: "brain",
      position: hubPos,
      data: {
        name,
        role,
        icon,
        modelLabel,
        visibility,
        approvalStatus,
        connectorCount: wiredConnectorIds.length,
        toolCount: wiredSimpleToolIds.length + extraAdvancedTools.length,
        skillCount: skills.length,
        guardrailCount: guardrails.length,
        execState: nodeExecStates["brain"] ?? "idle",
      } satisfies BrainNodeData,
    });

    // Left Spokes: Connectors, Friendly Tools, Advanced Tools, Skills, Knowledge
    const leftSpokes: { id: string; data: SpokeNodeData }[] = [];

    for (const cId of wiredConnectorIds) {
      const meta = FRIENDLY_BY_ID[cId];
      if (!meta) continue;
      leftSpokes.push({
        id: `connector:${cId}`,
        data: {
          category: "connector",
          itemId: cId,
          friendlyId: cId,
          label: meta.label,
          subtitle: summarizeCapabilityConfig(cId, capabilityConfigs[cId]),
          icon: meta.icon,
          configurable: true,
          execState: nodeExecStates[`connector:${cId}`] ?? "idle",
          onRemove: removeSpoke,
        },
      });
    }

    for (const fId of wiredSimpleToolIds) {
      const meta = FRIENDLY_BY_ID[fId];
      if (!meta) continue;
      leftSpokes.push({
        id: `tool:${fId}`,
        data: {
          category: "tool",
          itemId: fId,
          friendlyId: fId,
          label: meta.label,
          subtitle: summarizeCapabilityConfig(fId, capabilityConfigs[fId]),
          icon: meta.icon,
          configurable: true,
          execState: nodeExecStates[`tool:${fId}`] ?? "idle",
          onRemove: removeSpoke,
        },
      });
    }

    for (const tName of extraAdvancedTools) {
      const tl = catalog?.tools.find((t) => t.name === tName);
      leftSpokes.push({
        id: `tool:${tName}`,
        data: {
          category: "tool",
          itemId: tName,
          label: tName,
          subtitle: tl?.source ? `Advanced · ${tl.source}` : "Advanced Tool",
          icon: toolGlyph(tName),
          execState: nodeExecStates[`tool:${tName}`] ?? "idle",
          onRemove: removeSpoke,
        },
      });
    }

    for (const sId of skills) {
      const sk = catalog?.skills.find((s) => s.id === sId);
      leftSpokes.push({
        id: `skill:${sId}`,
        data: {
          category: "skill",
          itemId: sId,
          label: sk?.name || sId,
          subtitle: "Attached Skill",
          icon: "bookOpen",
          execState: nodeExecStates[`skill:${sId}`] ?? "idle",
          onRemove: removeSpoke,
        },
      });
    }

    for (const kn of knowledge) {
      leftSpokes.push({
        id: `knowledge:${kn.id}`,
        data: {
          category: "knowledge",
          itemId: kn.id,
          label: kn.label,
          subtitle: kn.note || "Knowledge Source",
          icon: "folder",
          execState: nodeExecStates[`knowledge:${kn.id}`] ?? "idle",
          onRemove: removeSpoke,
        },
      });
    }

    const leftGap = 122;
    const leftStartY = hubPos.y + 72 - ((leftSpokes.length - 1) * leftGap) / 2;
    leftSpokes.forEach((sp, idx) => {
      const pos = nodePositions[sp.id] ?? { x: 36, y: Math.round(leftStartY + idx * leftGap) };
      nodes.push({ id: sp.id, type: "spoke", position: pos, data: sp.data });
      const active = sp.data.execState === "running";
      const done = sp.data.execState === "done";
      edges.push({
        id: `e-${sp.id}-brain`,
        source: sp.id,
        target: "brain",
        type: "studio",
        data: {
          variant: "spoke",
          execState: active ? "running" : done ? "done" : "idle",
        } satisfies StudioEdgeData,
      });
    });

    // Right Spokes: Guardrails, Sub-Agents, Output Delivery
    const rightSpokes: { id: string; data: SpokeNodeData }[] = [];
    for (const gId of guardrails) {
      const gMeta = GUARDRAIL_ITEMS.find((g) => g.id === gId);
      rightSpokes.push({
        id: `guardrail:${gId}`,
        data: {
          category: "guardrail",
          itemId: gId,
          label: gMeta?.label || gId,
          subtitle: "Safety & Approval Gate",
          icon: "shield",
          execState: nodeExecStates[`guardrail:${gId}`] ?? "idle",
          onRemove: removeSpoke,
        },
      });
    }
    for (const subSlug of subAgents) {
      const ag = agents.find((a) => a.slug === subSlug);
      rightSpokes.push({
        id: `subagent:${subSlug}`,
        data: {
          category: "subagent",
          itemId: subSlug,
          label: ag?.name || subSlug,
          subtitle: "Delegated Sub-Agent",
          icon: safeGlyph(ag?.icon || "bot"),
          execState: nodeExecStates[`subagent:${subSlug}`] ?? "idle",
          onRemove: removeSpoke,
        },
      });
    }
    const outMeta = OUTPUT_FORMATS.find((o) => o.id === outputFormat) ?? OUTPUT_FORMATS[0];
    rightSpokes.push({
      id: `output:${outMeta.id}`,
      data: {
        category: "output",
        itemId: outMeta.id,
        label: outMeta.label,
        subtitle: "Primary Delivery Format",
        icon: outMeta.icon,
        execState: nodeExecStates["output"] ?? "idle",
      },
    });

    const rightGap = 104;
    const rightStartY = hubPos.y + 72 - ((rightSpokes.length - 1) * rightGap) / 2;
    rightSpokes.forEach((sp, idx) => {
      const pos = nodePositions[sp.id] ?? { x: 840, y: Math.round(rightStartY + idx * rightGap) };
      nodes.push({ id: sp.id, type: "spoke", position: pos, data: sp.data });
      const active = sp.data.execState === "running" || sp.data.execState === "approval";
      const done = sp.data.execState === "done";
      edges.push({
        id: `e-brain-${sp.id}`,
        source: "brain",
        target: sp.id,
        type: "studio",
        data: {
          variant: "spoke",
          execState:
            sp.data.execState === "approval"
              ? "approval"
              : active
                ? "running"
                : done
                  ? "done"
                  : "idle",
        } satisfies StudioEdgeData,
      });
    });

    return { rfNodes: nodes, rfEdges: edges };
  }, [
    name,
    role,
    icon,
    defaultModel,
    models,
    visibility,
    approvalStatus,
    wiredConnectorIds,
    wiredSimpleToolIds,
    extraAdvancedTools,
    capabilityConfigs,
    skills,
    subAgents,
    knowledge,
    guardrails,
    outputFormat,
    nodePositions,
    nodeExecStates,
    catalog,
    agents,
    removeSpoke,
  ]);

  // Build Phase 2 Multi-Step Workflow ReactFlow nodes & edges
  const { wfRfNodes, wfRfEdges } = useMemo(() => {
    const nodes: Node[] = wfNodes.map((n) => {
      const sr = wfStepRuns[n.id];
      const execState: WorkflowRFNodeData["execState"] = sr
        ? sr.status === "running"
          ? "running"
          : sr.status === "done"
            ? "done"
            : sr.status === "approval"
              ? "approval"
              : sr.status === "skipped"
                ? "skipped"
                : sr.status === "error" || sr.status === "rejected"
                  ? "error"
                  : "idle"
        : "idle";
      return {
        id: n.id,
        type: "wfStep",
        position: n.position,
        selected: selectedNodeId === n.id,
        data: {
          ...n.data,
          wfType: n.type,
          execState,
          durationMs: sr?.duration_ms,
          branchTaken: sr?.branch_taken,
          onRemoveNode: deleteWorkflowNode,
        } satisfies WorkflowRFNodeData,
      };
    });

    const edges: Edge[] = wfEdges.map((e) => {
      const srcRun = wfStepRuns[e.source];
      const tgtRun = wfStepRuns[e.target];
      const isSkipped = Boolean(
        tgtRun?.status === "skipped" ||
          (e.sourceHandle && srcRun?.branch_taken && srcRun.branch_taken !== e.sourceHandle),
      );
      const isRunning = tgtRun?.status === "running";
      const isApproval = tgtRun?.status === "approval";
      const isDone = !isSkipped && tgtRun?.status === "done";
      const execState: StudioEdgeData["execState"] = isSkipped
        ? "skipped"
        : isRunning
          ? "running"
          : isApproval
            ? "approval"
            : isDone
              ? "done"
              : "idle";
      const arrowColor = isSkipped
        ? "#d1d5e3"
        : isRunning
          ? "#0000c9"
          : isApproval
            ? "#d97706"
            : isDone
              ? "#059669"
              : e.sourceHandle === "true"
                ? "#0f766e"
                : e.sourceHandle === "false"
                  ? "#4f46e5"
                  : "#94a3b8";
      const branch = e.sourceHandle === "true" || e.sourceHandle === "false" ? e.sourceHandle : undefined;
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        sourceHandle: e.sourceHandle,
        targetHandle: e.targetHandle,
        label: e.label,
        type: "studio",
        markerEnd: { type: MarkerType.ArrowClosed, color: arrowColor, width: 14, height: 14, strokeWidth: 1.5 },
        data: {
          variant: "workflow",
          branch,
          execState,
          onDisconnect: disconnectWorkflowEdge,
        } satisfies StudioEdgeData,
      };
    });

    return { wfRfNodes: nodes, wfRfEdges: edges };
  }, [wfNodes, wfEdges, wfStepRuns, selectedNodeId, deleteWorkflowNode, disconnectWorkflowEdge]);

  const handleNodeDrag = useCallback(
    (_: unknown, node: Node) => {
      if (studioMode === "workflow") {
        setWfNodes((prev) =>
          prev.map((n) =>
            n.id === node.id
              ? { ...n, position: { x: Math.round(node.position.x), y: Math.round(node.position.y) } }
              : n,
          ),
        );
        return;
      }
      setNodePositions((prev) => ({
        ...prev,
        [node.id]: { x: Math.round(node.position.x), y: Math.round(node.position.y) },
      }));
    },
    [studioMode],
  );

  // Governance helpers
  const requiresAdminApproval = useMemo(() => {
    if (isAdmin) return false;
    if (isLead) return visibility === "global";
    return true;
  }, [isAdmin, isLead, visibility]);

  const validationWarnings = useMemo(() => {
    const warns: string[] = [];
    if (!name.trim()) warns.push(studioMode === "workflow" ? "Workflow name is required." : "Agent name is required.");
    if (visibility === "team" && !scopeTeamId) warns.push("Select a target team for Team visibility.");
    if (studioMode === "workflow") {
      if (!wfNodes.some((n) => n.type === "trigger")) warns.push("Workflow needs a Trigger start step.");
      const hasWriteStep = wfNodes.some(
        (n) =>
          n.data.capability_id === "conn_snow_write" ||
          n.data.capability_id === "conn_teams_webhook",
      );
      if (hasWriteStep && !wfNodes.some((n) => n.type === "approval")) {
        warns.push("GxP Tip: Add a Human Approval Gate before ServiceNow Write or Teams Webhook steps.");
      }
    } else {
      const hasWrite = tools.some((t) => WRITE_TOOLS.has(t));
      if (hasWrite && !guardrails.includes("human_approval_writes")) {
        warns.push("Write tools wired without the Human Approval on Writes guardrail node.");
      }
    }
    return warns;
  }, [studioMode, name, visibility, scopeTeamId, tools, guardrails, wfNodes]);

  function buildAugmentedSystemPrompt(): string {
    // Strip any previously generated studio rules block so re-saves stay clean
    const marker = "\n\n--- STUDIO CAPABILITY RULES ---";
    const base = systemPrompt.split(marker)[0].trim();
    const notes: string[] = [];
    const capLines = compileCapabilityInstructions(friendlyCapabilities, capabilityConfigs);
    if (capLines.length > 0) {
      notes.push("CONFIGURED CONNECTORS & TOOLS:\n" + capLines.join("\n"));
    }
    if (knowledge.length > 0) {
      notes.push(
        "WIRED KNOWLEDGE: " + knowledge.map((k) => `${k.label}${k.note ? ` (${k.note})` : ""}`).join("; "),
      );
    }
    if (outputFormat) {
      notes.push(`PREFERRED OUTPUT: ${outputFormat}`);
    }
    if (guardrails.includes("read_only_mode")) {
      notes.push("READ-ONLY GUARD: Never mutate ServiceNow tickets, changes, or databases.");
    }
    return notes.length ? `${base}${marker}\n${notes.join("\n")}` : base;
  }

  async function saveAgent(silent = false): Promise<AgentDefinition | null> {
    if (!name.trim()) {
      setFeedback({ ok: false, text: `Please enter a ${studioMode === "workflow" ? "workflow" : "agent"} name before saving.` });
      return null;
    }
    if (visibility === "team" && !scopeTeamId) {
      setFeedback({ ok: false, text: "Select a team when publishing with Team visibility." });
      return null;
    }
    setSaving(true);
    if (!silent) setFeedback(null);
    try {
      let payload: Record<string, unknown>;
      if (studioMode === "workflow") {
        const val = await apiRequest<{ valid: boolean; errors: string[]; warnings: string[] }>(
          "POST",
          "/api/agents/studio/validate-workflow",
          { workflow: { nodes: wfNodes, edges: wfEdges } },
        );
        if (!val.valid) {
          setFeedback({ ok: false, text: val.errors.join(" · ") || "Workflow graph validation failed." });
          return null;
        }
        const wfCapIds = Array.from(
          new Set(wfNodes.map((n) => n.data.capability_id).filter((x): x is string => Boolean(x))),
        );
        const wfUnderlyingTools = Array.from(
          new Set(wfCapIds.flatMap((id) => FRIENDLY_BY_ID[id]?.underlyingTools ?? [])),
        );
        payload = {
          name: name.trim(),
          role: role.trim() || "Multi-Step Agent Workflow",
          description: description.trim() || `Multi-step workflow: ${name.trim()}`,
          icon,
          kind: "workflow",
          default_model: defaultModel,
          system_prompt: systemPrompt.trim() || `Multi-step workflow "${name.trim()}"`,
          tools: wfUnderlyingTools,
          skills: [],
          visibility,
          scope_team_id: visibility === "team" ? Number(scopeTeamId) : null,
          canvas_config: {
            workflow: { nodes: wfNodes, edges: wfEdges } satisfies WorkflowGraphDef,
          },
        };
      } else {
        const mergedFromFriendly = friendlyCapabilities.flatMap(
          (id) => FRIENDLY_BY_ID[id]?.underlyingTools ?? [],
        );
        const knowledgeTools = knowledge.some((k) => k.id === "app-runbook") ? ["get_app_runbook"] : [];
        const allRawTools = Array.from(new Set([...tools, ...mergedFromFriendly, ...knowledgeTools]));
        const effectiveTools = guardrails.includes("read_only_mode")
          ? allRawTools.filter((t) => !WRITE_TOOLS.has(t))
          : allRawTools;
        const finalTools = subAgents.length > 0
          ? Array.from(new Set([...effectiveTools, "delegate_to_agent", "list_available_agents"]))
          : effectiveTools;

        payload = {
          name: name.trim(),
          role: role.trim() || "Custom Specialist Agent",
          description: description.trim() || `Custom specialist agent: ${name.trim()}`,
          icon,
          kind: "custom",
          default_model: defaultModel,
          system_prompt: buildAugmentedSystemPrompt(),
          tools: finalTools,
          skills,
          visibility,
          scope_team_id: visibility === "team" ? Number(scopeTeamId) : null,
          canvas_config: {
            sub_agents: subAgents,
            knowledge,
            guardrails,
            output_format: outputFormat,
            node_positions: nodePositions,
            friendly_capabilities: friendlyCapabilities,
            capability_configs: capabilityConfigs,
          },
        };
      }

      const saved = editingAgentId
        ? await apiRequest<AgentDefinition>("PATCH", `/api/agents/${editingAgentId}`, payload)
        : await apiRequest<AgentDefinition>("POST", "/api/agents", payload);

      setEditingAgentId(saved.id);
      setEditingSlug(saved.slug);
      setApprovalStatus(saved.approval_status || "approved");
      setDirty(false);
      await refreshMyAgents();
      onAgentsChanged();
      if (!silent) {
        setFeedback({
          ok: true,
          text:
            saved.approval_status === "pending"
              ? `Saved "${saved.name}" and submitted to the Admin Approvals Queue. You can still test it right here in Live Test Run.`
              : `Published "${saved.name}" (${saved.visibility}). Ready to use in Optimus!`,
        });
      }
      return saved;
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "Failed to save custom agent" });
      return null;
    } finally {
      setSaving(false);
    }
  }

  async function deleteCurrentAgent() {
    if (!editingAgentId) return;
    setSaving(true);
    try {
      await apiRequest("DELETE", `/api/agents/${editingAgentId}`);
      await refreshMyAgents();
      onAgentsChanged();
      resetToBlank();
      setFeedback({ ok: true, text: "Custom agent deleted." });
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "Failed to delete agent" });
    } finally {
      setSaving(false);
    }
  }

  async function runAiCoBuilder(sample?: string) {
    const q = (sample ?? coPrompt).trim();
    if (!q) return;
    if (sample) setCoPrompt(sample);
    setCoBusy(true);
    setFeedback(null);
    try {
      if (studioMode === "workflow") {
        const res = await apiRequest<{
          source: string;
          blueprint: {
            name: string;
            role: string;
            description: string;
            icon: string;
            workflow: WorkflowGraphDef;
          };
        }>("POST", "/api/agents/studio/generate-workflow", {
          prompt: q,
          model: defaultModel || undefined,
        });
        const bp = res.blueprint;
        const laidOut = autoLayoutWorkflowNodes(bp.workflow.nodes || [], bp.workflow.edges || []);
        setName(bp.name);
        setRole(bp.role || "Multi-Step Agent Workflow");
        setDescription(bp.description || "");
        setIcon(bp.icon || "layers");
        setWfNodes(laidOut);
        setWfEdges(bp.workflow.edges || []);
        setWfStepRuns({});
        setActiveReplayRunId(null);
        setSelectedNodeId("");
        setDirty(true);
        setRightTab("inspector");
        setFeedback({
          ok: true,
          text: `AI Workflow Co-Builder generated "${bp.name}" (${laidOut.length} steps). Click any node to fine-tune!`,
        });
        window.setTimeout(() => void fitView({ padding: 0.14, duration: 300 }), 45);
        return;
      }

      const res = await apiRequest<{ source: string; blueprint: StudioBlueprint }>(
        "POST",
        "/api/agents/studio/generate",
        { prompt: q, model: defaultModel || undefined },
      );
      applyBlueprint(
        res.blueprint,
        `AI Co-Builder wired "${res.blueprint.name}". Click any Connector or Tool node to customize its options!`,
      );
      setRightTab("inspector");
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "AI Co-Builder failed" });
    } finally {
      setCoBusy(false);
    }
  }

  function applyTraceToNodes(event: string, data: Record<string, unknown>) {
    // Phase 2 Workflow SSE trace events
    if (event === "workflow_start") {
      setActiveReplayRunId(null);
      const triggerNode = wfNodes.find((n) => n.type === "trigger");
      setWfStepRuns(
        triggerNode
          ? {
              [triggerNode.id]: {
                node_id: triggerNode.id,
                node_type: "trigger",
                label: triggerNode.data.label,
                status: "done",
                duration_ms: 1,
                output_text: "Workflow triggered.",
              },
            }
          : {},
      );
      return;
    }
    if (event === "workflow_node_start") {
      const nid = String(data.node_id || "");
      if (nid) {
        setWfStepRuns((prev) => ({
          ...prev,
          [nid]: {
            node_id: nid,
            node_type: String(data.node_type || ""),
            label: String(data.label || nid),
            status: "running",
            duration_ms: 0,
          },
        }));
      }
      return;
    }
    if (event === "workflow_node_done") {
      const nid = String(data.node_id || "");
      if (nid) {
        setWfStepRuns((prev) => ({
          ...prev,
          [nid]: {
            ...(prev[nid] ?? { node_id: nid, node_type: "", label: String(data.label || nid) }),
            label: String(data.label || prev[nid]?.label || nid),
            status: "done",
            duration_ms: Number(data.duration_ms || 0),
            output_text: String(data.output_preview || prev[nid]?.output_text || ""),
          },
        }));
      }
      return;
    }
    if (event === "workflow_branch_taken") {
      const nid = String(data.node_id || "");
      const branch = String(data.branch || "");
      const skipped = Array.isArray(data.skipped_nodes) ? (data.skipped_nodes as string[]) : [];
      setWfStepRuns((prev) => {
        const next = { ...prev };
        if (nid) {
          next[nid] = {
            ...(next[nid] ?? { node_id: nid, node_type: "condition", label: String(data.label || nid), duration_ms: 0 }),
            status: "done",
            branch_taken: branch,
            output_text: String(data.reason || `Branch: ${branch}`),
          };
        }
        for (const sid of skipped) {
          const snode = wfNodes.find((n) => n.id === sid);
          next[sid] = {
            node_id: sid,
            node_type: snode?.type || "",
            label: snode?.data.label || sid,
            status: "skipped",
            duration_ms: 0,
            output_text: `Skipped (${branch.toUpperCase()} branch was taken)`,
          };
        }
        return next;
      });
      return;
    }
    if (event === "workflow_node_error") {
      const nid = String(data.node_id || "");
      if (nid) {
        setWfStepRuns((prev) => ({
          ...prev,
          [nid]: {
            ...(prev[nid] ?? { node_id: nid, node_type: "", label: String(data.label || nid), duration_ms: 0 }),
            status: "error",
            output_text: String(data.error || "Step failed"),
          },
        }));
      }
      return;
    }
    if (event === "workflow_done") {
      setWfStepRuns((prev) => {
        const next = { ...prev };
        for (const k of Object.keys(next)) {
          if (next[k].status === "running") {
            next[k] = { ...next[k], status: "done" };
          }
        }
        return next;
      });
      void refreshWorkflowRuns();
      return;
    }

    if (event === "start") {
      setNodeExecStates({ brain: "running" });
    } else if (event === "tool_start" || event === "tool_result") {
      const tName = String(data.tool || "");
      const status: NodeExecState =
        event === "tool_start" ? "running" : data.status !== "error" ? "done" : "error";
      const matchingFriendly: Record<string, NodeExecState> = {};
      if (tName) {
        for (const cap of ALL_FRIENDLY_CAPABILITIES) {
          if (friendlyCapabilities.includes(cap.id) && cap.underlyingTools.includes(tName)) {
            matchingFriendly[`${cap.kind}:${cap.id}`] = status;
          }
        }
      }
      setNodeExecStates((prev) => ({
        ...prev,
        ...(event === "tool_start" ? { brain: "running" } : {}),
        ...(tName ? { [`tool:${tName}`]: status } : {}),
        ...matchingFriendly,
        ...(tName === "get_app_runbook" ? { "knowledge:app-runbook": status } : {}),
        ...(tName === "get_team_directory" ? { "knowledge:team-directory": status } : {}),
      }));
    } else if (event === "approval_required") {
      const act = data.action as PendingAction | undefined;
      const actArgs = (act?.arguments ?? {}) as Record<string, unknown>;
      const gateNodeId = act?.tool === "workflow_gate" ? String(actArgs.node_id || "") : "";
      if (gateNodeId) {
        setWfStepRuns((prev) => ({
          ...prev,
          [gateNodeId]: {
            ...(prev[gateNodeId] ?? { node_id: gateNodeId, node_type: "approval", label: act?.summary || "Approval Gate", duration_ms: 0 }),
            status: "approval",
            output_text: String(actArgs.prompt_question || act?.summary || "Paused for human decision"),
          },
        }));
      }
      setNodeExecStates((prev) => ({
        ...prev,
        "guardrail:human_approval_writes": "approval",
      }));
    } else if (event === "activity" && data.activity) {
      const act = data.activity as AgentActivityItem;
      if (act.kind === "guardrail") {
        setNodeExecStates((prev) => ({ ...prev, "guardrail:pfizer_workplace_scope": "approval" }));
      }
    } else if (event === "done") {
      if (studioMode === "workflow") {
        void refreshWorkflowRuns();
      }
      setNodeExecStates((prev) => {
        const next: Record<string, NodeExecState> = { ...prev, brain: "done", output: "done" };
        for (const k of Object.keys(next)) {
          if (next[k] === "running") next[k] = "done";
        }
        return next;
      });
    }
  }

  async function runLiveTest(e?: FormEvent) {
    e?.preventDefault();
    const q = testInput.trim();
    if (!q || testStreaming) return;

    let activeSlug = editingSlug;
    if (!editingAgentId || dirty) {
      const saved = await saveAgent(true);
      if (!saved) return;
      activeSlug = saved.slug;
    }

    setTestInput("");
    setTestStreaming(true);
    setNodeExecStates({ brain: "running" });
    if (studioMode === "workflow") {
      setWfStepRuns({});
      setActiveReplayRunId(null);
    }

    const userMsgId = `u-${Date.now()}`;
    const asstMsgId = `a-${Date.now()}`;
    setTestMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: q },
      { id: asstMsgId, role: "assistant", content: "", activities: [], actions: [] },
    ]);

    try {
      let cid = testConvId;
      if (!cid) {
        const chosenApp = testAppId ? apps.find((a) => a.id === Number(testAppId)) : null;
        const created = await apiRequest<ConversationSummary>("POST", "/api/conversations", {
          team_id: chosenApp?.team_id ?? selectableTeams[0]?.id ?? null,
          team_app_id: chosenApp?.id ?? null,
          title: `Studio Test · ${name.slice(0, 40)}`,
        });
        cid = created.id;
        setTestConvId(cid);
      }

      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;

      await streamSSE(
        `/api/conversations/${cid}/messages`,
        {
          prompt: q,
          mode: "Agent",
          model: defaultModel || undefined,
          agent_slug: activeSlug || "prime",
          studio_test: true,
        },
        (ev, payload) => {
          applyTraceToNodes(ev, payload);
          if (ev === "token") {
            const delta = String(payload.text ?? "");
            setTestMessages((prev) =>
              prev.map((m) => (m.id === asstMsgId ? { ...m, content: m.content + delta } : m)),
            );
          } else if (ev === "replace_text") {
            const nextTxt = String(payload.text ?? "");
            setTestMessages((prev) =>
              prev.map((m) => (m.id === asstMsgId ? { ...m, content: nextTxt } : m)),
            );
          } else if (ev === "activity" && payload.activity) {
            const act = payload.activity as AgentActivityItem;
            setTestMessages((prev) =>
              prev.map((m) =>
                m.id === asstMsgId ? { ...m, activities: [...(m.activities ?? []), act] } : m,
              ),
            );
          } else if (ev === "approval_required" && payload.action) {
            const action = payload.action as PendingAction;
            setTestMessages((prev) =>
              prev.map((m) =>
                m.id === asstMsgId ? { ...m, actions: [...(m.actions ?? []), action] } : m,
              ),
            );
          } else if (ev === "error") {
            const errTxt = String(payload.message ?? "Test execution failed.");
            setNodeExecStates((prev) => ({ ...prev, brain: "error" }));
            setTestMessages((prev) =>
              prev.map((m) => (m.id === asstMsgId ? { ...m, content: m.content || errTxt } : m)),
            );
          }
        },
        ctrl.signal,
      );
    } catch (err) {
      setNodeExecStates((prev) => ({ ...prev, brain: "error" }));
      setTestMessages((prev) =>
        prev.map((m) =>
          m.id === asstMsgId
            ? { ...m, content: err instanceof Error ? err.message : "Test failed" }
            : m,
        ),
      );
    } finally {
      setTestStreaming(false);
    }
  }

  async function decideTestAction(actionId: number, decision: ApprovalDecision) {
    if (testStreaming) return;
    setTestStreaming(true);
    setNodeExecStates((prev) => ({ ...prev, brain: "running", "guardrail:human_approval_writes": "done" }));
    const asstMsgId = `a-res-${Date.now()}`;
    const nextActionStatus: PendingAction["status"] = decision === "reject" ? "rejected" : "approved";
    const commentText = (testGateInputs[actionId] || "").trim();
    setTestMessages((prev) => [
      ...prev.map((m) => ({
        ...m,
        actions: m.actions?.map((a) =>
          a.id === actionId ? { ...a, status: nextActionStatus } : a,
        ),
      })),
      { id: asstMsgId, role: "assistant", content: "", activities: [], actions: [] },
    ]);
    try {
      await streamSSE(
        `/api/actions/${actionId}/decide`,
        {
          approved: decision !== "reject",
          decision,
          comment: commentText,
          mode: "Agent",
          agent_slug: editingSlug || "prime",
          model: defaultModel || undefined,
        },
        (ev, payload) => {
          applyTraceToNodes(ev, payload);
          if (ev === "token") {
            const delta = String(payload.text ?? "");
            setTestMessages((prev) =>
              prev.map((m) => (m.id === asstMsgId ? { ...m, content: m.content + delta } : m)),
            );
          } else if (ev === "replace_text") {
            setTestMessages((prev) =>
              prev.map((m) => (m.id === asstMsgId ? { ...m, content: String(payload.text ?? "") } : m)),
            );
          } else if (ev === "activity" && payload.activity) {
            const act = payload.activity as AgentActivityItem;
            setTestMessages((prev) =>
              prev.map((m) =>
                m.id === asstMsgId ? { ...m, activities: [...(m.activities ?? []), act] } : m,
              ),
            );
          } else if (ev === "approval_required" && payload.action) {
            const nextAct = payload.action as PendingAction;
            setTestMessages((prev) =>
              prev.map((m) =>
                m.id === asstMsgId ? { ...m, actions: [...(m.actions ?? []), nextAct] } : m,
              ),
            );
          }
        },
      );
      if (studioMode === "workflow") {
        void refreshWorkflowRuns();
      }
    } finally {
      setTestStreaming(false);
    }
  }

  const dq = drawerSearch.trim().toLowerCase();
  const filteredConnectors = FRIENDLY_CONNECTORS.filter(
    (c) => !dq || c.label.toLowerCase().includes(dq) || c.shortDesc.toLowerCase().includes(dq),
  );
  const filteredSimpleTools = FRIENDLY_TOOLS.filter(
    (t) => !dq || t.label.toLowerCase().includes(dq) || t.shortDesc.toLowerCase().includes(dq),
  );
  const filteredRawTools = (catalog?.tools ?? []).filter(
    (t) =>
      !dq ||
      t.name.toLowerCase().includes(dq) ||
      t.source.toLowerCase().includes(dq) ||
      t.description.toLowerCase().includes(dq),
  );
  const filteredSkills = (catalog?.skills ?? []).filter(
    (s) =>
      !STUDIO_EXCLUDED_SKILLS.has(s.id) &&
      (!dq ||
        s.name.toLowerCase().includes(dq) ||
        s.id.toLowerCase().includes(dq) ||
        s.description.toLowerCase().includes(dq)),
  );
  const delegatableAgents = agents.filter(
    (a) =>
      a.slug !== "prime" &&
      a.slug !== editingSlug &&
      (!dq || a.name.toLowerCase().includes(dq) || a.description.toLowerCase().includes(dq)),
  );

  const selectedSpokeNode = studioMode === "specialist" ? rfNodes.find((n) => n.id === selectedNodeId && n.type === "spoke") : undefined;
  const selectedSpokeData = selectedSpokeNode?.data as SpokeNodeData | undefined;
  const selectedWfNode = studioMode === "workflow" ? wfNodes.find((n) => n.id === selectedNodeId) : undefined;

  const wfBrowserNode = useMemo(() => {
    if (wfSelectedBrowserNodeId) {
      const exact = wfNodes.find((n) => n.id === wfSelectedBrowserNodeId);
      if (exact) return exact;
    }
    return wfNodes.find((n) => n.data.capability_id === "tool_use_browser") ?? null;
  }, [wfNodes, wfSelectedBrowserNodeId]);

  const hasBrowserInActiveMode =
    studioMode === "workflow"
      ? Boolean(wfBrowserNode)
      : friendlyCapabilities.includes("tool_use_browser");

  const activeBrowserScript: BrowserNavigationScript | undefined =
    studioMode === "workflow"
      ? wfBrowserNode?.data.capability_config?.browser_script
      : capabilityConfigs.tool_use_browser?.browser_script;

  const railItems: { id: DrawerTab; label: string; icon: Glyph; count?: number }[] =
    studioMode === "workflow"
      ? [
          { id: "wf_templates", label: "Workflow Templates", icon: "app" },
          {
            id: "wf_connectors",
            label: "Connectors",
            icon: "plug",
            count: wfNodes.filter((n) => n.type === "connector").length,
          },
          {
            id: "wf_tools",
            label: "Tools",
            icon: "wrench",
            count: wfNodes.filter((n) => n.type === "tool").length,
          },
          {
            id: "wf_agents",
            label: "Specialist Agents",
            icon: "bot",
            count: wfNodes.filter((n) => n.type === "agent").length,
          },
          {
            id: "wf_logic",
            label: "Logic & Flow",
            icon: "sliders",
            count: wfNodes.filter((n) =>
              ["condition", "parallel", "merge", "approval", "output"].includes(n.type),
            ).length,
          },
          {
            id: "wf_history",
            label: "Run History",
            icon: "history",
            count: workflowRuns?.length ?? 0,
          },
        ]
      : [
          { id: "templates", label: "Starter Blueprints", icon: "app" },
          { id: "connectors", label: "Connectors", icon: "plug", count: wiredConnectorIds.length },
          {
            id: "tools",
            label: "Tools",
            icon: "wrench",
            count: wiredSimpleToolIds.length + extraAdvancedTools.length,
          },
          { id: "skills", label: "Skills", icon: "bookOpen", count: skills.length },
          { id: "knowledge", label: "Knowledge & Runbooks", icon: "folder", count: knowledge.length },
          { id: "guardrails", label: "Guardrails & Gates", icon: "shield", count: guardrails.length },
          { id: "subagents", label: "Sub-Agents", icon: "bot", count: subAgents.length },
          { id: "output", label: "Output Format", icon: "fileOutput" },
        ];

  function toggleDrawer(tab: DrawerTab) {
    setDrawerSearch("");
    setActiveDrawer((prev) => (prev === tab ? null : tab));
  }

  const drawerTitle = railItems.find((r) => r.id === activeDrawer)?.label ?? "";

  const activeAgentObj = (myCustomAgents ?? []).find((a) => a.id === editingAgentId);
  const agentSwitcherLabel = activeAgentObj
    ? `${activeAgentObj.kind === "workflow" ? "[Flow] " : ""}${activeAgentObj.name} (${activeAgentObj.visibility || "private"}${activeAgentObj.approval_status === "pending" ? " · Pending" : ""})`
    : studioMode === "workflow"
      ? "+ New Agent Workflow"
      : "+ New Specialist Agent";
  const visibilityLabel =
    visibility === "global" ? "Global" : visibility === "team" ? "Whole Team" : "Private";
  const teamSelectLabel =
    selectableTeams.find((t) => t.id === Number(scopeTeamId))?.name ?? "Select team…";
  const modelOverrideObj = models.find((m) => m.ref === defaultModel);
  const modelOverrideLabel = defaultModel
    ? modelOverrideObj
      ? `${modelOverrideObj.label} (${modelOverrideObj.provider_label})`
      : defaultModel
    : "Workspace Default (Auto)";
  const testAppObj = apps.find((a) => a.id === Number(testAppId));
  const testAppLabel = testAppObj
    ? `App: ${testAppObj.name} (${testAppObj.number})`
    : "Standalone Context (No App)";

  return (
    <div className="miro-studio-page">
      {/* Clean Miro-Inspired Top Header Bar */}
      <header className="miro-studio-header">
        <div className="miro-studio-header-left">
          <button type="button" className="btn-back" onClick={onBack}>
            <Icon name="back" size={14} />
            <span>Back</span>
          </button>

          <span className="miro-studio-vdiv" aria-hidden="true" />

          <div className="miro-studio-brand">
            <span className="miro-studio-mark" aria-hidden="true">
              <Icon name="sparkle" size={15} />
            </span>
            <span className="miro-studio-brand-title">Agent Studio</span>
          </div>

          <div className="miro-mode-switch" role="tablist" aria-label="Agent Studio builder mode">
            <button
              type="button"
              role="tab"
              aria-selected={studioMode === "specialist"}
              className={`miro-mode-btn${studioMode === "specialist" ? " is-active" : ""}`}
              onClick={() => switchStudioMode("specialist")}
            >
              <Icon name="bot" size={13} />
              <span>Specialist</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={studioMode === "workflow"}
              className={`miro-mode-btn${studioMode === "workflow" ? " is-active" : ""}`}
              onClick={() => switchStudioMode("workflow")}
            >
              <Icon name="layers" size={13} />
              <span>Workflow</span>
            </button>
          </div>

          <MiroPillSelect
            value={editingAgentId ?? (studioMode === "workflow" ? "__new_wf__" : "__new_sp__")}
            label={agentSwitcherLabel}
            ariaLabel="Switch custom agent or workflow"
            className="is-switcher"
            onChange={(val) => {
              if (val === "__new_sp__" || !val) {
                resetToBlank("specialist");
                return;
              }
              if (val === "__new_wf__") {
                resetToBlank("workflow");
                return;
              }
              const target = (myCustomAgents ?? []).find((a) => a.id === Number(val));
              if (target) loadAgentIntoStudio(target);
            }}
          >
            <option value="__new_sp__">+ New Specialist Agent</option>
            <option value="__new_wf__">+ New Agent Workflow (Multi-Step)</option>
            {(myCustomAgents ?? []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.kind === "workflow" ? "[Flow] " : ""}
                {a.name} ({a.visibility || "private"}
                {a.approval_status === "pending" ? " · Pending" : ""})
              </option>
            ))}
          </MiroPillSelect>

          {validationWarnings.length > 0 ? (
            <span
              className="studio-status-chip tone-yellow"
              title={validationWarnings.join(" · ")}
            >
              <Icon name="alert" size={12} />
              <span>
                {validationWarnings.length} check{validationWarnings.length === 1 ? "" : "s"}
              </span>
            </span>
          ) : dirty ? (
            <span className="studio-status-chip tone-neutral">Unsaved changes</span>
          ) : editingAgentId ? (
            <span
              className={`studio-status-chip ${
                approvalStatus === "pending" ? "tone-yellow" : "tone-success"
              }`}
            >
              <Icon name={approvalStatus === "pending" ? "shield" : "check"} size={11} />
              <span>{approvalStatus === "pending" ? "Pending Approval" : "Published"}</span>
            </span>
          ) : null}
        </div>

        <div className="miro-studio-header-right">
          <MiroPillSelect
            value={visibility}
            label={visibilityLabel}
            ariaLabel="Agent visibility"
            className="is-compact"
            onChange={(val) => {
              setVisibility(val as "private" | "team" | "global");
              setDirty(true);
            }}
          >
            <option value="private">Private</option>
            <option value="team">Whole Team</option>
            <option value="global">Global</option>
          </MiroPillSelect>

          {visibility === "team" ? (
            <MiroPillSelect
              value={scopeTeamId}
              label={teamSelectLabel}
              ariaLabel="Select team"
              className="is-compact"
              onChange={(val) => {
                setScopeTeamId(val ? Number(val) : "");
                setDirty(true);
              }}
            >
              <option value="">Select team…</option>
              {selectableTeams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </MiroPillSelect>
          ) : null}

          <button
            type="button"
            className={`miro-btn miro-btn-secondary${rightOpen && rightTab === "test" ? " is-active" : ""}`}
            onClick={() => {
              setRightTab("test");
              setRightOpen(true);
            }}
          >
            <Icon name="activity" size={14} />
            <span>Test Run</span>
          </button>

          <button
            type="button"
            className="miro-btn miro-btn-primary"
            disabled={saving}
            onClick={() => void saveAgent(false)}
            title={
              requiresAdminApproval
                ? "Saves your agent and submits it to the Admin Approvals Queue"
                : "Saves and publishes your agent immediately"
            }
          >
            <Icon name={saving ? "loader" : "check"} size={14} className={saving ? "spin" : undefined} />
            <span>
              {saving
                ? "Saving…"
                : requiresAdminApproval
                  ? "Request Approval"
                  : "Save & Publish"}
            </span>
          </button>
        </div>
      </header>

      {/* Studio Tab Bar (visible when Browsing Script tab is opened or Use Browser is wired) */}
      {browserScriptTabOpen || hasBrowserInActiveMode ? (
        <div className="bscript-tab-bar" role="tablist" aria-label="Agent Studio workspace tabs">
          <button
            type="button"
            role="tab"
            aria-selected={studioViewTab === "canvas"}
            className={`bscript-tab-btn${studioViewTab === "canvas" ? " is-active" : ""}`}
            onClick={() => setStudioViewTab("canvas")}
          >
            <Icon name="layout" size={13} />
            <span>{studioMode === "workflow" ? "Workflow Canvas" : "Agent Canvas"}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={studioViewTab === "browser-script"}
            className={`bscript-tab-btn${studioViewTab === "browser-script" ? " is-active" : ""}`}
            onClick={() => {
              setBrowserScriptTabOpen(true);
              setStudioViewTab("browser-script");
            }}
          >
            <Icon name="code" size={13} />
            <span>
              Browsing Script
              {activeBrowserScript?.steps?.length
                ? ` (${activeBrowserScript.steps.length} steps)`
                : ""}
            </span>
          </button>
        </div>
      ) : null}

      {/* Full-Bleed Stark White Whiteboard Stage OR Browsing Script Tab */}
      {studioViewTab === "browser-script" ? (
        <main className="miro-studio-stage is-script-mode">
          <BrowserScriptStudioTab
            initialScript={activeBrowserScript}
            model={defaultModel}
            onSave={(script: BrowserNavigationScript) => {
              if (studioMode === "workflow" && wfBrowserNode) {
                updateWorkflowNode(wfBrowserNode.id, {
                  capability_config: {
                    ...(FRIENDLY_BY_ID.tool_use_browser?.defaultConfig ?? {}),
                    ...(wfBrowserNode.data.capability_config ?? {}),
                    browser_script: script,
                  },
                });
              } else {
                updateCapabilityConfig("tool_use_browser", { browser_script: script });
              }
              setFeedback({
                ok: true,
                text: `Attached Playwright navigation script "${script.name}" (${script.steps.length} steps) to Use Browser.`,
              });
            }}
            onBackToCanvas={() => setStudioViewTab("canvas")}
          />
        </main>
      ) : (
      <main className="miro-studio-stage">
        {/* Unobstructed Canvas Viewport */}
        <div className={`miro-canvas-viewport${rightOpen ? " has-right" : ""}`}>
          {feedback ? (
            <div className={`miro-studio-toast ${feedback.ok ? "is-ok" : "is-err"}`} role="status">
              <Icon name={feedback.ok ? "check" : "alert"} size={14} />
              <span className="miro-studio-toast-text">{feedback.text}</span>
              <button
                type="button"
                className="miro-icon-btn is-xs"
                onClick={() => setFeedback(null)}
                aria-label="Dismiss notice"
              >
                <Icon name="close" size={12} />
              </button>
            </div>
          ) : null}

          <section
            className="miro-studio-canvas"
            aria-label={studioMode === "workflow" ? "Multi-Step Agent Workflow Canvas" : "Agent Hub-and-Spoke Whiteboard"}
          >
            <ReactFlow
              nodes={studioMode === "workflow" ? wfRfNodes : rfNodes}
              edges={studioMode === "workflow" ? wfRfEdges : rfEdges}
              nodeTypes={NODE_TYPES}
              onNodeDrag={handleNodeDrag}
              onNodeDragStop={handleNodeDrag}
              edgeTypes={EDGE_TYPES}
              onConnect={studioMode === "workflow" ? handleWfConnect : undefined}
              connectionLineType={ConnectionLineType.SmoothStep}
              connectionLineStyle={{ stroke: "#0000c9", strokeWidth: 2, strokeDasharray: "6 4" }}
              connectionRadius={28}
              elementsSelectable
              edgesFocusable={studioMode === "workflow"}
              onPaneClick={() => {
                setActiveDrawer(null);
                if (studioMode === "workflow") setSelectedNodeId("");
              }}
              onNodeClick={(_, node) => {
                setSelectedNodeId(node.id);
                setRightOpen(true);
                if (rightTab === "cobuilder") setRightTab("inspector");
              }}
              fitView
              fitViewOptions={{ padding: 0.14 }}
              minZoom={0.35}
              maxZoom={1.55}
              proOptions={{ hideAttribution: true }}
            >
              <Background variant={BackgroundVariant.Dots} gap={22} size={1.25} color="#d6d9e4" />
              <Controls showInteractive={false} position="bottom-left" className="miro-rf-controls" />
              <MiniMap
                position="bottom-left"
                className="miro-rf-minimap"
                nodeStrokeWidth={2}
                pannable
                zoomable
                nodeColor={(n) => {
                  if (n.type === "brain") return "#0000c9";
                  if (n.type === "wfStep") {
                    const wt = (n.data as WorkflowRFNodeData | undefined)?.wfType;
                    if (wt === "trigger" || wt === "output") return "#0000c9";
                    if (wt === "connector") return "#0284c7";
                    if (wt === "tool") return "#4262ff";
                    if (wt === "condition" || wt === "approval") return "#ffd02f";
                    if (wt === "parallel") return "#0fbcb0";
                    if (wt === "merge") return "#6366f1";
                    return "#3b82f6";
                  }
                  const cat = (n.data as SpokeNodeData | undefined)?.category;
                  if (cat === "connector") return "#0284c7";
                  if (cat === "skill") return "#0fbcb0";
                  if (cat === "tool") return "#4262ff";
                  if (cat === "knowledge") return "#16a34a";
                  if (cat === "guardrail") return "#ffd02f";
                  if (cat === "subagent") return "#6366f1";
                  return "#0000c9";
                }}
              />
            </ReactFlow>
          </section>

          {/* Floating Bottom Miro Canvas Action Pill */}
          <div className="miro-bottom-bar" role="toolbar" aria-label="Canvas quick actions">
            <button
              type="button"
              className="miro-btn miro-btn-yellow is-sm"
              onClick={() => {
                setRightTab("cobuilder");
                setRightOpen(true);
              }}
            >
              <Icon name="sparkle" size={14} />
              <span>AI Co-Builder</span>
            </button>

            <span className="miro-bar-div" aria-hidden="true" />

            <button
              type="button"
              className="miro-btn miro-btn-ghost is-sm"
              onClick={() => {
                if (studioMode === "workflow") {
                  setWfNodes((prev) => autoLayoutWorkflowNodes(prev, wfEdges));
                  setDirty(true);
                } else {
                  setNodePositions({});
                }
                window.setTimeout(() => void fitView({ padding: 0.14, duration: 280 }), 35);
              }}
              title={
                studioMode === "workflow"
                  ? "Auto-arrange workflow steps cleanly left-to-right"
                  : "Re-arrange nodes cleanly around the Agent Hub"
              }
            >
              <Icon name="layout" size={14} />
              <span>Auto Layout</span>
            </button>

            <button
              type="button"
              className="miro-btn miro-btn-ghost is-sm"
              onClick={() => void fitView({ padding: 0.14, duration: 260 })}
              title="Fit board to view"
            >
              <Icon name="search" size={14} />
              <span>Fit View</span>
            </button>

            <span className="miro-bar-div" aria-hidden="true" />

            <button
              type="button"
              className={`miro-btn miro-btn-ghost is-sm${rightOpen ? " is-active-ghost" : ""}`}
              onClick={() => setRightOpen((v) => !v)}
              title={rightOpen ? "Hide right inspector panel" : "Show right inspector panel"}
            >
              <Icon name="sliders" size={14} />
              <span>{rightOpen ? "Hide Panel" : "Inspector"}</span>
            </button>
          </div>
        </div>

        {/* Floating Left Miro Tool Rail (Intuitive Icons + Separate Connectors & Tools Menus) */}
        <nav className="miro-left-rail" aria-label="Canvas building blocks">
          {railItems.map((item) => {
            const isOpen = activeDrawer === item.id;
            return (
              <button
                key={item.id}
                type="button"
                className={`miro-rail-btn${isOpen ? " is-active" : ""}`}
                onClick={() => toggleDrawer(item.id)}
                title={item.label}
                aria-label={item.label}
                aria-pressed={isOpen}
              >
                <Icon name={item.icon} size={18} />
                {typeof item.count === "number" && item.count > 0 ? (
                  <span className="miro-rail-badge">{item.count}</span>
                ) : null}
              </button>
            );
          })}
        </nav>

        {/* Floating Left Capability Drawer */}
        {activeDrawer ? (
          <aside className="miro-drawer" aria-label={drawerTitle}>
            <div className="miro-drawer-header">
              <div>
                <div className="miro-drawer-title">{drawerTitle}</div>
                <div className="miro-drawer-sub">
                  {activeDrawer === "templates"
                    ? "One-click starter boards you can customize"
                    : activeDrawer === "wf_templates"
                      ? "Ready-to-run multi-step flows with branching & gates"
                      : activeDrawer === "connectors" || activeDrawer === "wf_connectors"
                        ? "Enterprise systems & webhooks with guided setup"
                        : activeDrawer === "tools"
                          ? toolsSubTab === "simple"
                            ? "Easy-to-configure capabilities (switch to Advanced for raw tools)"
                            : "Power-user view of every underlying backend tool"
                          : activeDrawer === "wf_tools"
                            ? "Click any tool to append a guided step to your flow"
                            : activeDrawer === "wf_agents"
                              ? "Chain built-in or custom specialist agents in sequence"
                              : activeDrawer === "wf_logic"
                                ? "Control flow: conditions, parallel fan-out, gates & output"
                                : activeDrawer === "wf_history"
                                  ? "Click any past run to replay step status & I/O on the canvas"
                                  : activeDrawer === "output"
                                    ? "Choose the primary deliverable format"
                                    : "Click any item to wire or unwire on the board"}
                </div>
              </div>
              <button
                type="button"
                className="miro-icon-btn"
                onClick={() => setActiveDrawer(null)}
                aria-label="Close drawer"
              >
                <Icon name="close" size={14} />
              </button>
            </div>

            {/* Simple / Advanced Switcher inside Tools Drawer */}
            {activeDrawer === "tools" ? (
              <div className="miro-drawer-subtabs">
                <div className="miro-segmented is-two" role="tablist" aria-label="Tools complexity">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={toolsSubTab === "simple"}
                    className={`miro-seg-btn${toolsSubTab === "simple" ? " is-active" : ""}`}
                    onClick={() => {
                      setToolsSubTab("simple");
                      setDrawerSearch("");
                    }}
                  >
                    <span>Simple</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={toolsSubTab === "advanced"}
                    className={`miro-seg-btn${toolsSubTab === "advanced" ? " is-active" : ""}`}
                    onClick={() => {
                      setToolsSubTab("advanced");
                      setDrawerSearch("");
                    }}
                  >
                    <span>Advanced ({tools.length})</span>
                  </button>
                </div>
              </div>
            ) : null}

            {(activeDrawer === "connectors" ||
              activeDrawer === "tools" ||
              activeDrawer === "skills" ||
              activeDrawer === "subagents" ||
              activeDrawer === "wf_connectors" ||
              activeDrawer === "wf_tools" ||
              activeDrawer === "wf_agents") ? (
              <div className="miro-drawer-search-wrap">
                <label className="miro-search-field">
                  <Icon name="search" size={14} />
                  <input
                    value={drawerSearch}
                    onChange={(e) => setDrawerSearch(e.target.value)}
                    placeholder={`Search ${drawerTitle.toLowerCase()}…`}
                  />
                  {drawerSearch ? (
                    <button
                      type="button"
                      className="miro-search-clear"
                      onClick={() => setDrawerSearch("")}
                      aria-label="Clear search"
                    >
                      <Icon name="close" size={11} />
                    </button>
                  ) : null}
                </label>
              </div>
            ) : null}

            <div className="miro-drawer-body">
              {/* Starter Blueprints (Zero Pink/Red Cards!) */}
              {activeDrawer === "templates" ? (
                <div className="miro-template-grid">
                  {STARTER_BLUEPRINTS.map((tpl) => (
                    <button
                      key={tpl.id}
                      type="button"
                      className={`miro-template-card tone-${tpl.tone}`}
                      onClick={() =>
                        applyBlueprint(
                          tpl.blueprint,
                          `Loaded "${tpl.blueprint.name}" blueprint onto the board.`,
                          tpl.friendlyIds,
                          tpl.configOverrides,
                        )
                      }
                    >
                      <div className="miro-template-top">
                        <span className="miro-template-badge">{tpl.badge}</span>
                        <span className="miro-template-meta">
                          {tpl.friendlyIds.length} modules · {tpl.blueprint.skills.length} skills
                        </span>
                      </div>
                      <div className="miro-template-name">{tpl.blueprint.name}</div>
                      <div className="miro-template-desc">{tpl.blueprint.description}</div>
                    </button>
                  ))}
                </div>
              ) : null}

              {/* Connectors Menu (Separate from Tools!) */}
              {activeDrawer === "connectors" ? (
                <div className="miro-list">
                  {filteredConnectors.map((c) => {
                    const active = friendlyCapabilities.includes(c.id);
                    return (
                      <button
                        key={c.id}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => toggleFriendlyCapability(c.id, true)}
                      >
                        <span className="miro-list-icon tone-sky">
                          <Icon name={c.icon} size={15} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{c.label}</div>
                          <div className="miro-list-desc">{c.shortDesc}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                  {filteredConnectors.length === 0 ? (
                    <div className="miro-drawer-empty">No connectors match "{drawerSearch}".</div>
                  ) : null}
                </div>
              ) : null}

              {/* Tools Menu: Simple (Default) vs Advanced (Existing Raw Tools) */}
              {activeDrawer === "tools" && toolsSubTab === "simple" ? (
                <div className="miro-list">
                  {filteredSimpleTools.map((t) => {
                    const active = friendlyCapabilities.includes(t.id);
                    return (
                      <button
                        key={t.id}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => toggleFriendlyCapability(t.id, true)}
                      >
                        <span className="miro-list-icon tone-lavender">
                          <Icon name={t.icon} size={15} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{t.label}</div>
                          <div className="miro-list-desc">{t.shortDesc}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                  {filteredSimpleTools.length === 0 ? (
                    <div className="miro-drawer-empty">No tools match "{drawerSearch}".</div>
                  ) : null}
                </div>
              ) : null}

              {activeDrawer === "tools" && toolsSubTab === "advanced" ? (
                <div className="miro-list">
                  {filteredRawTools.map((t) => {
                    const active = tools.includes(t.name);
                    return (
                      <button
                        key={t.name}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => {
                          setTools((prev) =>
                            prev.includes(t.name) ? prev.filter((x) => x !== t.name) : [...prev, t.name],
                          );
                          setDirty(true);
                        }}
                      >
                        <span className="miro-list-icon tone-lavender">
                          <Icon name={toolGlyph(t.name)} size={14} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{t.name}</div>
                          <div className="miro-list-desc">{t.description || t.source}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                  {filteredRawTools.length === 0 ? (
                    <div className="miro-drawer-empty">No advanced tools match "{drawerSearch}".</div>
                  ) : null}
                </div>
              ) : null}

              {/* Skills */}
              {activeDrawer === "skills" ? (
                <div className="miro-list">
                  <div className="miro-skill-hint">
                    <Icon name="sparkle" size={14} />
                    <span>
                      Not able to find suitable skill? First create one using{" "}
                      {onOpenSkillStudio ? (
                        <button
                          type="button"
                          className="miro-skill-hint-link"
                          onClick={onOpenSkillStudio}
                        >
                          Skill Studio
                        </button>
                      ) : (
                        <strong>Skill Studio</strong>
                      )}
                      .
                    </span>
                  </div>
                  {filteredSkills.map((s) => {
                    const active = skills.includes(s.id);
                    return (
                      <button
                        key={s.id}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => {
                          setSkills((prev) =>
                            prev.includes(s.id) ? prev.filter((x) => x !== s.id) : [...prev, s.id],
                          );
                          setDirty(true);
                        }}
                      >
                        <span className="miro-list-icon tone-teal">
                          <Icon name="bookOpen" size={14} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{s.name}</div>
                          <div className="miro-list-desc">{s.description || s.id}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                  {filteredSkills.length === 0 ? (
                    <div className="miro-drawer-empty">No skills match "{drawerSearch}".</div>
                  ) : null}
                </div>
              ) : null}

              {/* Knowledge (Sage Green — Zero Pink/Red!) */}
              {activeDrawer === "knowledge" ? (
                <div className="miro-list">
                  {KNOWLEDGE_ITEMS.map((kn) => {
                    const active = knowledge.some((k) => k.id === kn.id);
                    return (
                      <button
                        key={kn.id}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => {
                          setKnowledge((prev) =>
                            prev.some((k) => k.id === kn.id) ? prev.filter((k) => k.id !== kn.id) : [...prev, kn],
                          );
                          setDirty(true);
                        }}
                      >
                        <span className="miro-list-icon tone-sage">
                          <Icon name="folder" size={14} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{kn.label}</div>
                          <div className="miro-list-desc">{kn.note}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : null}

              {/* Guardrails */}
              {activeDrawer === "guardrails" ? (
                <div className="miro-list">
                  {GUARDRAIL_ITEMS.map((g) => {
                    const active = guardrails.includes(g.id);
                    return (
                      <button
                        key={g.id}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => {
                          setGuardrails((prev) =>
                            prev.includes(g.id) ? prev.filter((x) => x !== g.id) : [...prev, g.id],
                          );
                          setDirty(true);
                        }}
                      >
                        <span className="miro-list-icon tone-yellow">
                          <Icon name="shield" size={14} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{g.label}</div>
                          <div className="miro-list-desc">{g.desc}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : null}

              {/* Sub-Agents (Indigo-Mist — Zero Coral/Red!) */}
              {activeDrawer === "subagents" ? (
                <div className="miro-list">
                  {delegatableAgents.map((ag) => {
                    const active = subAgents.includes(ag.slug);
                    return (
                      <button
                        key={ag.slug}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => {
                          setSubAgents((prev) =>
                            prev.includes(ag.slug) ? prev.filter((x) => x !== ag.slug) : [...prev, ag.slug],
                          );
                          setDirty(true);
                        }}
                      >
                        <span className="miro-list-icon tone-indigo">
                          <Icon name={safeGlyph(ag.icon || "bot")} size={14} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{ag.name}</div>
                          <div className="miro-list-desc">{ag.description || ag.role}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                  {delegatableAgents.length === 0 ? (
                    <div className="miro-drawer-empty">No other agents available to delegate to.</div>
                  ) : null}
                </div>
              ) : null}

              {/* Output Format */}
              {activeDrawer === "output" ? (
                <div className="miro-list">
                  {OUTPUT_FORMATS.map((o) => {
                    const active = outputFormat === o.id;
                    return (
                      <button
                        key={o.id}
                        type="button"
                        className={`miro-list-item${active ? " is-wired" : ""}`}
                        onClick={() => {
                          setOutputFormat(o.id);
                          setDirty(true);
                        }}
                      >
                        <span className="miro-list-icon tone-ink">
                          <Icon name={o.icon} size={14} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{o.label}</div>
                          <div className="miro-list-desc">{o.desc}</div>
                        </div>
                        <span className={`miro-check-dot${active ? " is-checked" : ""}`}>
                          {active ? <Icon name="check" size={11} /> : null}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : null}

              {/* PHASE 2 WORKFLOW DRAWER VIEWS */}
              {activeDrawer === "wf_templates" ? (
                <div className="miro-template-grid">
                  {WORKFLOW_TEMPLATES.map((tpl) => (
                    <button
                      key={tpl.id}
                      type="button"
                      className={`miro-template-card tone-${tpl.tone}`}
                      onClick={() => applyWorkflowTemplate(tpl)}
                    >
                      <div className="miro-template-top">
                        <span className="miro-template-badge">{tpl.badge}</span>
                        <span className="miro-template-meta">
                          {tpl.workflow.nodes.length} steps
                        </span>
                      </div>
                      <div className="miro-template-name">{tpl.name}</div>
                      <div className="miro-template-desc">{tpl.description}</div>
                    </button>
                  ))}
                </div>
              ) : null}

              {activeDrawer === "wf_connectors" ? (
                <div className="miro-list">
                  {filteredConnectors.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      className="miro-list-item"
                      onClick={() =>
                        addWorkflowStep("connector", {
                          label: c.label,
                          capability_id: c.id,
                          capability_config: { ...c.defaultConfig },
                        })
                      }
                    >
                      <span className="miro-list-icon tone-sky">
                        <Icon name={c.icon} size={15} />
                      </span>
                      <div className="miro-list-text">
                        <div className="miro-list-title">{c.label}</div>
                        <div className="miro-list-desc">{c.shortDesc}</div>
                      </div>
                      <span className="miro-add-pill">+ Add</span>
                    </button>
                  ))}
                </div>
              ) : null}

              {activeDrawer === "wf_tools" ? (
                <div className="miro-list">
                  {filteredSimpleTools.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      className="miro-list-item"
                      onClick={() =>
                        addWorkflowStep("tool", {
                          label: t.label,
                          capability_id: t.id,
                          capability_config: { ...t.defaultConfig },
                        })
                      }
                    >
                      <span className="miro-list-icon tone-lavender">
                        <Icon name={t.icon} size={15} />
                      </span>
                      <div className="miro-list-text">
                        <div className="miro-list-title">{t.label}</div>
                        <div className="miro-list-desc">{t.shortDesc}</div>
                      </div>
                      <span className="miro-add-pill">+ Add</span>
                    </button>
                  ))}
                </div>
              ) : null}

              {activeDrawer === "wf_agents" ? (
                <div className="miro-list">
                  {delegatableAgents
                    .filter((a) => a.kind !== "workflow")
                    .map((ag) => (
                      <button
                        key={ag.slug}
                        type="button"
                        className="miro-list-item"
                        onClick={() =>
                          addWorkflowStep("agent", {
                            label: ag.name,
                            agent_slug: ag.slug,
                            instructions: `Analyze prior step findings and produce ${ag.role.toLowerCase()} insights.`,
                          })
                        }
                      >
                        <span className="miro-list-icon tone-indigo">
                          <Icon name={safeGlyph(ag.icon || "bot")} size={14} />
                        </span>
                        <div className="miro-list-text">
                          <div className="miro-list-title">{ag.name}</div>
                          <div className="miro-list-desc">{ag.description || ag.role}</div>
                        </div>
                        <span className="miro-add-pill">+ Add</span>
                      </button>
                    ))}
                </div>
              ) : null}

              {activeDrawer === "wf_logic" ? (
                <div className="miro-list">
                  {WORKFLOW_LOGIC_BLOCKS.map((blk) => (
                    <button
                      key={blk.id}
                      type="button"
                      className="miro-list-item"
                      onClick={() => addWorkflowStep(blk.wfType, blk.defaultData)}
                    >
                      <span className={`miro-list-icon tone-${blk.tone}`}>
                        <Icon name={blk.icon} size={14} />
                      </span>
                      <div className="miro-list-text">
                        <div className="miro-list-title">{blk.label}</div>
                        <div className="miro-list-desc">{blk.desc}</div>
                      </div>
                      <span className="miro-add-pill">+ Add</span>
                    </button>
                  ))}
                </div>
              ) : null}

              {activeDrawer === "wf_history" ? (
                <div className="miro-list">
                  {!editingAgentId ? (
                    <div className="miro-drawer-empty">
                      Save and run this workflow in Test Run to inspect durable execution history here.
                    </div>
                  ) : (workflowRuns ?? []).length === 0 ? (
                    <div className="miro-drawer-empty">
                      No runs recorded yet. Open <strong>Test Run</strong> to execute this workflow!
                    </div>
                  ) : (
                    (workflowRuns ?? []).map((run) => {
                      const active = activeReplayRunId === run.id;
                      return (
                        <button
                          key={run.id}
                          type="button"
                          className={`wf-run-card${active ? " is-active" : ""}`}
                          onClick={() => replayWorkflowRun(run)}
                        >
                          <div className="wf-run-card-top">
                            <span className={`studio-status-chip ${run.status === "completed" ? "tone-success" : run.status === "paused" ? "tone-yellow" : "tone-neutral"}`}>
                              {run.status}
                            </span>
                            <span className="wf-run-card-dur">
                              #{run.id} · {(run.duration_ms / 1000).toFixed(1)}s
                            </span>
                          </div>
                          <div className="wf-run-card-prompt" title={run.prompt}>
                            {run.prompt || "(No prompt)"}
                          </div>
                          <div className="wf-run-card-meta">
                            {run.steps.length} steps · Click to replay on canvas
                          </div>
                        </button>
                      );
                    })
                  )}
                </div>
              ) : null}
            </div>
          </aside>
        ) : null}

        {/* Floating Right Sheet (Inspector | Co-Builder | Test Run) */}
        {rightOpen ? (
          <aside className="miro-right-sheet" aria-label="Agent Studio inspector and test runner">
            <div className="miro-sheet-top">
              <div className="miro-segmented" role="tablist" aria-label="Studio panel mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightTab === "inspector"}
                  className={`miro-seg-btn${rightTab === "inspector" ? " is-active" : ""}`}
                  onClick={() => setRightTab("inspector")}
                >
                  <Icon name="sliders" size={13} />
                  <span>Inspector</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightTab === "cobuilder"}
                  className={`miro-seg-btn${rightTab === "cobuilder" ? " is-active" : ""}`}
                  onClick={() => setRightTab("cobuilder")}
                >
                  <Icon name="sparkle" size={13} />
                  <span>Co-Builder</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightTab === "test"}
                  className={`miro-seg-btn${rightTab === "test" ? " is-active" : ""}`}
                  onClick={() => setRightTab("test")}
                >
                  <Icon name="activity" size={13} />
                  <span>Test Run</span>
                </button>
              </div>

              <button
                type="button"
                className="miro-icon-btn"
                onClick={() => setRightOpen(false)}
                title="Collapse panel"
                aria-label="Collapse panel"
              >
                <Icon name="close" size={14} />
              </button>
            </div>

            <div className="miro-sheet-body">
              {/* TAB 1: NODE INSPECTOR */}
              {rightTab === "inspector" ? (
                studioMode === "workflow" && selectedWfNode ? (
                  <WorkflowInspector
                    node={selectedWfNode}
                    allNodes={wfNodes}
                    agents={agents}
                    teams={approvedTeams}
                    models={models}
                    stepRun={wfStepRuns[selectedWfNode.id]}
                    onUpdateNode={updateWorkflowNode}
                    onDeleteNode={deleteWorkflowNode}
                    onBackToSettings={() => setSelectedNodeId("")}
                    onOpenBrowserScript={(nodeId) => {
                      setWfSelectedBrowserNodeId(nodeId);
                      setBrowserScriptTabOpen(true);
                      setStudioViewTab("browser-script");
                    }}
                  />
                ) : selectedSpokeData ? (
                  <div className="miro-form-stack">
                    <div className="miro-inspector-bar">
                      <button
                        type="button"
                        className="miro-btn miro-btn-secondary is-sm"
                        onClick={() => setSelectedNodeId("brain")}
                      >
                        <Icon name="back" size={13} />
                        <span>Agent Hub</span>
                      </button>
                      <span
                        className={`studio-status-chip ${
                          selectedSpokeData.category === "connector"
                            ? "tone-sky"
                            : selectedSpokeData.category === "skill"
                              ? "tone-teal"
                              : selectedSpokeData.category === "knowledge"
                                ? "tone-success"
                                : selectedSpokeData.category === "guardrail"
                                  ? "tone-yellow"
                                  : "tone-lavender"
                        }`}
                      >
                        {categoryLabel(selectedSpokeData.category)}
                      </span>
                    </div>

                    <div className="miro-card-flat">
                      <div className="miro-card-heading">{selectedSpokeData.label}</div>
                      <p className="miro-card-copy">
                        {selectedSpokeData.friendlyId
                          ? FRIENDLY_BY_ID[selectedSpokeData.friendlyId]?.shortDesc
                          : selectedSpokeData.category === "tool"
                            ? catalog?.tools.find((t) => t.name === selectedSpokeData.itemId)?.description ||
                              "Wired advanced tool."
                            : selectedSpokeData.category === "skill"
                              ? catalog?.skills.find((s) => s.id === selectedSpokeData.itemId)?.description ||
                                "Attached skill guidance."
                              : selectedSpokeData.category === "guardrail"
                                ? GUARDRAIL_ITEMS.find((g) => g.id === selectedSpokeData.itemId)?.desc ||
                                  "Safety guardrail."
                                : selectedSpokeData.subtitle}
                      </p>

                      {/* Guided Connector / Simple Tool Node Configurator */}
                      {selectedSpokeData.friendlyId ? (
                        <CapabilityConfigEditor
                          capId={selectedSpokeData.friendlyId}
                          config={capabilityConfigs[selectedSpokeData.friendlyId] ?? {}}
                          teams={approvedTeams}
                          onUpdate={(patch) =>
                            updateCapabilityConfig(selectedSpokeData.friendlyId!, patch)
                          }
                          onOpenBrowserScript={() => {
                            setBrowserScriptTabOpen(true);
                            setStudioViewTab("browser-script");
                          }}
                        />
                      ) : null}

                      {selectedSpokeData.category === "knowledge" ? (
                        <label className="miro-field">
                          <span className="miro-field-label">Instruction Note for Agent</span>
                          <textarea
                            className="miro-textarea"
                            rows={3}
                            value={
                              knowledge.find((k) => k.id === selectedSpokeData.itemId)?.note || ""
                            }
                            onChange={(e) => {
                              const kid = selectedSpokeData.itemId;
                              setKnowledge((prev) =>
                                prev.map((k) => (k.id === kid ? { ...k, note: e.target.value } : k)),
                              );
                              setDirty(true);
                            }}
                          />
                        </label>
                      ) : null}

                      {selectedSpokeData.category !== "output" ? (
                        <button
                          type="button"
                          className="miro-btn miro-btn-secondary is-sm"
                          style={{ alignSelf: "flex-start" }}
                          onClick={() =>
                            removeSpoke(
                              selectedSpokeData.category,
                              selectedSpokeData.itemId,
                              selectedSpokeData.friendlyId,
                            )
                          }
                        >
                          <Icon name="close" size={13} />
                          <span>Disconnect Node</span>
                        </button>
                      ) : null}
                    </div>
                  </div>
                ) : (
                  <div className="miro-form-stack">
                    <div className={`miro-gov-banner ${requiresAdminApproval ? "is-yellow" : "is-success"}`}>
                      <Icon name="shield" size={15} />
                      <span>
                        {isAdmin
                          ? "Admin: publishes immediately with no approval required."
                          : isLead
                            ? visibility === "global"
                              ? "Team Lead: Global agents require Admin approval before everyone can use them."
                              : "Team Lead: Private & Team agents publish immediately without approval."
                            : "Member: Build & test freely here; publishing submits to the Admin Approvals Queue."}
                      </span>
                    </div>

                    <label className="miro-field">
                      <span className="miro-field-label">
                        {studioMode === "workflow" ? "Workflow Name" : "Agent Name"}
                      </span>
                      <input
                        className="miro-input"
                        value={name}
                        onChange={(e) => {
                          setName(e.target.value);
                          setDirty(true);
                        }}
                        placeholder={
                          studioMode === "workflow"
                            ? "e.g. P1 Parallel RCA & War-Room Alert"
                            : "e.g. GxP Release Auditor"
                        }
                      />
                    </label>

                    <label className="miro-field">
                      <span className="miro-field-label">Role / Subtitle</span>
                      <input
                        className="miro-input"
                        value={role}
                        onChange={(e) => {
                          setRole(e.target.value);
                          setDirty(true);
                        }}
                        placeholder="e.g. Change Risk Specialist"
                      />
                    </label>

                    <div className="miro-field">
                      <span className="miro-field-label">Model Override</span>
                      <MiroPillSelect
                        value={defaultModel}
                        label={modelOverrideLabel}
                        ariaLabel="Model Override"
                        className="is-field-select"
                        onChange={(val) => {
                          setDefaultModel(val);
                          setDirty(true);
                        }}
                      >
                        <option value="">Workspace Default (Auto)</option>
                        {models.map((m) => (
                          <option key={m.ref} value={m.ref}>
                            {m.label} ({m.provider_label})
                          </option>
                        ))}
                      </MiroPillSelect>
                    </div>

                    <div className="miro-field">
                      <span className="miro-field-label">Hub Icon</span>
                      <div className="miro-icon-grid">
                        {ICON_CHOICES.map((ic) => (
                          <button
                            key={ic.id}
                            type="button"
                            className={`miro-icon-pick${icon === ic.id ? " is-selected" : ""}`}
                            title={ic.label}
                            aria-label={ic.label}
                            onClick={() => {
                              setIcon(ic.id);
                              setDirty(true);
                            }}
                          >
                            <Icon name={ic.id} size={15} />
                          </button>
                        ))}
                      </div>
                    </div>

                    <label className="miro-field">
                      <span className="miro-field-label">Routing Description (read by Prime)</span>
                      <textarea
                        className="miro-textarea"
                        rows={2}
                        value={description}
                        onChange={(e) => {
                          setDescription(e.target.value);
                          setDirty(true);
                        }}
                        placeholder="When should Prime delegate to this specialist?"
                      />
                    </label>

                    {studioMode === "specialist" ? (
                      <label className="miro-field">
                        <span className="miro-field-label">System Instructions</span>
                        <textarea
                          className="miro-textarea"
                          rows={5}
                          value={systemPrompt}
                          onChange={(e) => {
                            setSystemPrompt(e.target.value);
                            setDirty(true);
                          }}
                          placeholder="Define the agent's expertise, step-by-step workflow, and constraints…"
                        />
                      </label>
                    ) : (
                      <div className="miro-card-flat">
                        <div className="miro-card-heading">Canvas Controls</div>
                        <p className="miro-card-copy" style={{ margin: 0 }}>
                          Click any step card on the canvas to configure its Connector, Tool, Condition, or
                          Approval Gate. Drag from a right dot to a left dot to connect steps, or click any
                          connecting line to remove it.
                        </p>
                      </div>
                    )}

                    {editingAgentId ? (
                      <div className="miro-danger-row">
                        <span className="miro-slug-tag">{editingSlug}</span>
                        <button
                          type="button"
                          className="miro-btn miro-btn-danger is-sm"
                          disabled={saving}
                          onClick={() => void deleteCurrentAgent()}
                        >
                          <span>{studioMode === "workflow" ? "Delete Workflow" : "Delete Agent"}</span>
                        </button>
                      </div>
                    ) : null}
                  </div>
                )
              ) : null}

              {/* TAB 2: AI CO-BUILDER */}
              {rightTab === "cobuilder" ? (
                <div className="miro-form-stack">
                  <div className="miro-cobuilder-hero">
                    <span className="studio-status-chip tone-promo">
                      {studioMode === "workflow" ? "AI WORKFLOW CO-BUILDER" : "AI CO-BUILDER"}
                    </span>
                    <h3 className="miro-section-title">
                      {studioMode === "workflow" ? "Describe your multi-step flow" : "Describe your specialist"}
                    </h3>
                    <p className="miro-card-copy">
                      {studioMode === "workflow"
                        ? "Describe the sequence, parallel checks, If/Else conditions, and human approval gates you need. Prime generates the complete auto-laid-out workflow DAG."
                        : "Tell Prime what this agent should accomplish. It automatically designs the Hub persona and wires Connectors, Tools, Skills, Knowledge, Guardrails & Output onto your board."}
                    </p>
                  </div>

                  <textarea
                    className="miro-textarea"
                    rows={5}
                    value={coPrompt}
                    onChange={(e) => setCoPrompt(e.target.value)}
                    placeholder={
                      studioMode === "workflow"
                        ? "e.g. Run ServiceNow Read-Only and Dynatrace Fetch Logs in parallel, synthesize RCA, branch if P1, pause for human approval, then update ServiceNow…"
                        : "e.g. Create a Release Readiness Auditor that checks ServiceNow CAB changes, verifies Dynatrace health, pauses for approval before adding work notes, and outputs a summary report…"
                    }
                  />

                  <button
                    type="button"
                    className="miro-btn miro-btn-primary is-full"
                    disabled={coBusy || coPrompt.trim().length < 6}
                    onClick={() => void runAiCoBuilder()}
                  >
                    <Icon name={coBusy ? "loader" : "sparkle"} size={15} className={coBusy ? "spin" : undefined} />
                    <span>
                      {coBusy
                        ? studioMode === "workflow"
                          ? "Designing Workflow…"
                          : "Wiring Whiteboard…"
                        : studioMode === "workflow"
                          ? "Generate Workflow DAG"
                          : "Auto-Build Canvas"}
                    </span>
                  </button>

                  <div className="miro-examples-block">
                    <div className="miro-micro-label">TRY AN EXAMPLE</div>
                    <div className="miro-examples-list">
                      {(studioMode === "workflow" ? WORKFLOW_COBUILDER_EXAMPLES : COBUILDER_EXAMPLES).map((ex) => (
                        <button
                          key={ex.tag}
                          type="button"
                          className={`miro-example-tile tone-${ex.tone}`}
                          disabled={coBusy}
                          onClick={() => void runAiCoBuilder(ex.prompt)}
                        >
                          <span className="miro-example-tag">{ex.tag}</span>
                          <span className="miro-example-text">{ex.prompt}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              ) : null}

              {/* TAB 3: LIVE TEST RUN */}
              {rightTab === "test" ? (
                <div className="miro-test-wrap">
                  <div className="miro-test-toolbar">
                    <MiroPillSelect
                      value={testAppId}
                      label={testAppLabel}
                      ariaLabel="Select application context for test run"
                      className="is-flex"
                      onChange={(val) => {
                        setTestAppId(val ? Number(val) : "");
                        setTestConvId(null);
                        setTestMessages([]);
                        setNodeExecStates({});
                      }}
                    >
                      <option value="">Standalone Context (No App)</option>
                      {apps
                        .filter((a) => a.configured && a.approval_status === "approved")
                        .map((a) => (
                          <option key={a.id} value={a.id}>
                            App: {a.name} ({a.number})
                          </option>
                        ))}
                    </MiroPillSelect>
                    <button
                      type="button"
                      className="miro-btn miro-btn-secondary is-sm"
                      onClick={() => {
                        setTestConvId(null);
                        setTestMessages([]);
                        setNodeExecStates({});
                        setWfStepRuns({});
                        setActiveReplayRunId(null);
                      }}
                      title="Reset test conversation"
                    >
                      <span>Clear</span>
                    </button>
                  </div>

                  <div className="miro-test-log">
                    {testMessages.length === 0 ? (
                      <div className="miro-test-empty">
                        <span className="miro-test-empty-icon">
                          <Icon name="activity" size={20} />
                        </span>
                        <div className="miro-test-empty-title">
                          {studioMode === "workflow" ? "Live Workflow Replay" : "Live Canvas Trace"}
                        </div>
                        <p>
                          {studioMode === "workflow" ? (
                            <>
                              Run a test prompt below. Each <strong>Workflow Step</strong>,{" "}
                              <strong>Parallel Branch</strong>, <strong>Condition</strong>, and{" "}
                              <strong>Approval Gate</strong> lights up live on the canvas.
                            </>
                          ) : (
                            <>
                              Send a test prompt below. Your <strong>Agent Hub</strong>, <strong>Connectors</strong>,{" "}
                              <strong>Tools</strong>, and <strong>Output</strong> nodes light up live as it runs.
                            </>
                          )}
                        </p>
                      </div>
                    ) : (
                      testMessages.map((msg) => (
                        <div key={msg.id} className={msg.role === "user" ? "miro-test-user" : "miro-test-assistant"}>
                          {msg.role === "user" ? (
                            msg.content
                          ) : (
                            <>
                              {msg.activities && msg.activities.length > 0 ? (
                                <div className="miro-test-steps">
                                  {msg.activities.slice(-4).map((act) => (
                                    <div key={act.id} className="miro-test-step">
                                      <Icon name="check" size={11} />
                                      <span>{act.label}</span>
                                    </div>
                                  ))}
                                </div>
                              ) : null}
                              {msg.content ? (
                                <Suspense fallback={<div>{msg.content}</div>}>
                                  <MarkdownBody content={msg.content} />
                                </Suspense>
                              ) : testStreaming ? (
                                <span className="miro-test-running">
                                  <Icon name="loader" size={13} className="spin" />
                                  <span>Running agent…</span>
                                </span>
                              ) : null}
                              {msg.actions && msg.actions.filter((a) => a.status === "pending").length > 0 ? (
                                <div className="miro-approval-card">
                                  {msg.actions
                                    .filter((a) => a.status === "pending")
                                    .map((act) => {
                                      const actArgs = (act.arguments || {}) as Record<string, unknown>;
                                      const isInputGate =
                                        act.tool === "workflow_gate" && actArgs.gate_mode === "input";
                                      return (
                                        <div key={act.id} className="miro-approval-item">
                                          <div className="miro-approval-title">
                                            <Icon name={isInputGate ? "chat" : "shield"} size={13} />
                                            <span>
                                              {isInputGate ? "Input Required: " : "Approval Needed: "}
                                              {act.summary}
                                            </span>
                                          </div>
                                          {isInputGate ? (
                                            <input
                                              className="miro-input is-sm-input"
                                              value={testGateInputs[act.id] || ""}
                                              onChange={(e) =>
                                                setTestGateInputs((prev) => ({
                                                  ...prev,
                                                  [act.id]: e.target.value,
                                                }))
                                              }
                                              placeholder={
                                                String(actArgs.input_placeholder || "") ||
                                                "Enter value or justification to continue…"
                                              }
                                            />
                                          ) : null}
                                          <div className="miro-approval-btns">
                                            <button
                                              type="button"
                                              className="miro-btn miro-btn-primary is-xs"
                                              onClick={() => void decideTestAction(act.id, "allow_once")}
                                            >
                                              <span>{isInputGate ? "Submit & Continue" : "Approve"}</span>
                                            </button>
                                            <button
                                              type="button"
                                              className="miro-btn miro-btn-danger is-xs"
                                              onClick={() => void decideTestAction(act.id, "reject")}
                                            >
                                              <span>Deny</span>
                                            </button>
                                          </div>
                                        </div>
                                      );
                                    })}
                                </div>
                              ) : null}
                            </>
                          )}
                        </div>
                      ))
                    )}
                  </div>

                  <form onSubmit={(e) => void runLiveTest(e)} className="miro-test-form">
                    <input
                      className="miro-input is-pill-input"
                      value={testInput}
                      onChange={(e) => setTestInput(e.target.value)}
                      placeholder={`Test ${name || "your agent"}…`}
                      disabled={testStreaming}
                    />
                    <button
                      type="submit"
                      className="miro-btn miro-btn-primary is-sm"
                      disabled={testStreaming || !testInput.trim()}
                    >
                      {testStreaming ? (
                        <Icon name="loader" size={14} className="spin" />
                      ) : (
                        <span>Run</span>
                      )}
                    </button>
                  </form>
                </div>
              ) : null}
            </div>
          </aside>
        ) : null}
      </main>
      )}
    </div>
  );
}

export default function AgentStudioView(props: {
  user: User;
  teams: Team[];
  apps: TeamApp[];
  models: ModelOption[];
  agents: AgentDefinition[];
  initialAgentId?: number | null;
  onBack: () => void;
  onOpenSkillStudio?: () => void;
  onAgentsChanged: () => void;
}) {
  return (
    <ReactFlowProvider>
      <AgentStudioInner {...props} />
    </ReactFlowProvider>
  );
}
