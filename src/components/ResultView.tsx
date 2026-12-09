import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  downloadAuthenticatedFile,
  fetchAuthenticatedBlobUrl,
  fetchAuthenticatedText,
  formatBytes,
} from "../api";
import type {
  AgentActivityItem,
  ApprovalDecision,
  Artifact,
  BrowserFrameData,
  ChatAttachment,
  CopilotMode,
  DqlResultData,
  MetricSeries,
  PendingAction,
  SessionFile,
  SqlResultData,
  TodoPlanState,
  ToolTraceItem,
} from "../types";
import { Icon, type Glyph } from "./Icons";
import { ShareResourceModal } from "./ShareResourceModal";
import { TelemetryChart } from "./TelemetryChart";

const MarkdownBody = lazy(() => import("./MarkdownBody"));

export const RESULT_TABS = ["Solution Overview", "Human in loop", "Visualize", "Browser", "Files"] as const;
export type ResultTab = (typeof RESULT_TABS)[number];

export interface WorkflowProgressPill {
  node_id: string;
  label: string;
  status: string;
  duration_ms?: number;
  branch_taken?: string;
}

export interface ActiveTurnView {
  prompt: string;
  content: string;
  mode: CopilotMode;
  model: string;
  agent?: string;
  agentSlug?: string;
  skill: string;
  file: string;
  diagram: string[];
  toolTrace: ToolTraceItem[];
  activities: AgentActivityItem[];
  workflowSteps?: WorkflowProgressPill[];
  todo?: TodoPlanState | null;
  sessionPermissions: string[];
  artifacts: Artifact[];
  actions: PendingAction[];
  files: SessionFile[];
  streaming: boolean;
  error?: string | null;
}

function activityGlyph(icon?: string): Glyph {
  const map: Record<string, Glyph> = {
    star: "star",
    ticket: "ticket",
    activity: "activity",
    terminal: "terminal",
    sliders: "sliders",
    wrench: "sliders",
    layout: "layout",
    globe: "globe",
    shield: "shield",
    file: "file",
    alert: "alert",
    sparkle: "sparkle",
    check: "check",
    database: "database",
    book: "book",
    team: "team",
    app: "app",
    layers: "layers",
    code: "code",
    plug: "plug",
    cpu: "cpu",
    folder: "folder",
  };
  return map[icon || ""] ?? "sparkle";
}

const TOOL_VERB_MAP: Record<string, string> = {
  "init task plan": "Created task plan",
  "update todo step": "Updated checklist",
  "update session context": "Saved session memory",
  "read session memory": "Read session memory",
  "browser open": "Opened page",
  "browser click": "Clicked element",
  "browser scroll": "Scrolled page",
  "browser query": "Inspected page",
  "browser screenshot": "Captured screenshot",
  "browser fill": "Entered text",
  "create html dashboard": "Built live dashboard",
  "generate html dashboard": "Built animated dashboard",
  "update html dashboard": "Updated live dashboard",
  "generate html presentation": "Built animated presentation",
  "generate solution visual": "Built interactive visual",
  "analyze uploaded pdf": "Analyzed PDF document",
  "read session file": "Read file",
  "write session file": "Wrote file",
  "list session files": "Listed workspace files",
  "run python script": "Ran Python script",
  "install sandbox packages": "Installed sandbox libraries",
  "run shell command": "Ran shell command",
  "inspect database schema": "Inspected database schema",
  "run readonly sql query": "Ran SQL query",
  "validate sql dialect": "Validated SQL query",
  "query dynatrace dql": "Ran Dynatrace DQL",
  "search dynatrace logs": "Searched Dynatrace logs",
  "get dynatrace metrics": "Checked Dynatrace metrics",
  "list dynatrace problems": "Checked Dynatrace problems",
  "get app runbook": "Checked application runbook",
  "list incidents": "Checked ServiceNow incidents",
  "get incident": "Inspected incident",
  "list changes": "Checked change requests",
  "create environment": "Created environment",
  "add db connection": "Added database connector",
  "add nas connection": "Added storage connector",
  "store vault secret": "Stored encrypted secret",
  "list vault secrets": "Checked Credential Vault",
  "create python connector": "Created custom connector",
  "attach reusable connector": "Attached custom connector",
  "list reusable connectors": "Checked custom connectors",
  "configure app agents": "Updated active agents",
  "list available agents": "Checked available agents",
  "configure servicenow": "Updated ServiceNow",
  "configure dynatrace": "Updated Dynatrace",
  "add integration": "Added integration",
  "add app skill": "Added application skill",
  "add custom tool": "Registered custom tool",
  "delegate to agent": "Delegated to specialist",
};

function humanizeActivity(step: AgentActivityItem): { verb: string; detail: string } {
  const raw = (step.label || "").trim();
  const detail = (step.detail || "").trim();
  const low = raw.toLowerCase();

  if (low.includes("analyzing request")) return { verb: "Analyzing request", detail };
  if (low.endsWith("thinking...") || low.endsWith("thinking…")) return { verb: "Reasoning", detail };
  if (low.startsWith("polished executive output")) return { verb: "Formatted response", detail: "" };
  if (low.startsWith("continuing todo.md")) {
    return { verb: raw.replace(/TODO\.md/gi, "plan"), detail };
  }

  const runMatch = raw.match(/^.+?\s+running\s+(.+)$/i);
  if (runMatch) {
    const key = runMatch[1].trim().toLowerCase().replace(/_/g, " ");
    const mapped = TOOL_VERB_MAP[key];
    if (mapped) return { verb: mapped, detail };
    return { verb: key.charAt(0).toUpperCase() + key.slice(1), detail };
  }

  return { verb: raw || "Working", detail };
}

export function CopilotTodoCard({
  todo,
  streaming,
  compact = false,
}: {
  todo?: TodoPlanState | null;
  streaming?: boolean;
  compact?: boolean;
}) {
  const [expanded, setExpanded] = useState(true);
  const prevStreamingRef = useRef(Boolean(streaming));

  useEffect(() => {
    if (streaming) {
      setExpanded(true);
    } else if (prevStreamingRef.current && !streaming && todo && todo.remaining === 0 && todo.total > 5) {
      setExpanded(false);
    }
    prevStreamingRef.current = Boolean(streaming);
  }, [streaming, todo]);

  if (!todo || !todo.steps || todo.steps.length === 0) return null;

  const pct = todo.total > 0 ? Math.round((todo.completed / todo.total) * 100) : 0;
  const allDone = todo.total > 0 && todo.remaining === 0;

  return (
    <div
      className={`vsc-todo-card${compact ? " is-compact" : ""}${allDone ? " is-complete" : ""}`}
      role="region"
      aria-label="Task plan checklist"
    >
      <button
        type="button"
        className="vsc-todo-head"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
      >
        <div className="vsc-todo-head-left">
          <span className={`vsc-todo-badge-icon${allDone ? " is-done" : streaming ? " is-working" : ""}`}>
            <Icon
              name={allDone ? "check" : streaming ? "loader" : "layers"}
              size={12}
              className={!allDone && streaming ? "spin" : undefined}
            />
          </span>
          <span className="vsc-todo-kicker">Plan</span>
          {todo.goal ? <span className="vsc-todo-goal">{todo.goal}</span> : null}
        </div>
        <div className="vsc-todo-head-right">
          <span className={`vsc-todo-fraction${allDone ? " is-done" : ""}`}>
            {todo.completed} / {todo.total}
          </span>
          <Icon name="chevron" size={13} className={`vsc-chevron${expanded ? " is-open" : ""}`} />
        </div>
      </button>

      <div className="vsc-todo-track" aria-hidden="true">
        <div className="vsc-todo-fill" style={{ width: `${pct}%` }} />
      </div>

      {expanded ? (
        <ol className="vsc-todo-list">
          {todo.steps.map((st) => {
            const parts = st.text.split(" — ");
            const mainText = parts[0];
            const evidence = parts.length > 1 ? parts.slice(1).join(" — ") : "";
            return (
              <li key={`${st.step}-${mainText}`} className={`vsc-todo-row is-${st.status}`}>
                <span className="vsc-todo-mark" aria-label={st.status}>
                  {st.status === "done" ? (
                    <Icon name="check" size={11} />
                  ) : st.status === "in_progress" ? (
                    <Icon name="loader" size={11} className="spin" />
                  ) : st.status === "blocked" ? (
                    <Icon name="alert" size={11} />
                  ) : (
                    <span className="vsc-todo-dot" />
                  )}
                </span>
                <div className="vsc-todo-row-body">
                  <span className="vsc-todo-row-text">{mainText}</span>
                  {evidence ? <span className="vsc-todo-row-evidence">{evidence}</span> : null}
                </div>
              </li>
            );
          })}
        </ol>
      ) : null}
    </div>
  );
}

export function CopilotActivityTimeline({
  activities,
  streaming,
  agentName,
  compact = false,
  defaultExpanded = false,
}: {
  activities: AgentActivityItem[];
  streaming: boolean;
  agentName: string;
  compact?: boolean;
  defaultExpanded?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded || streaming);
  const prevStreamingRef = useRef(streaming);

  useEffect(() => {
    if (streaming) {
      setExpanded(true);
    } else if (prevStreamingRef.current && !streaming && !defaultExpanded) {
      setExpanded(false);
    }
    prevStreamingRef.current = streaming;
  }, [streaming, defaultExpanded]);

  if (!activities.length && !streaming) return null;

  const latest = activities[activities.length - 1];
  const latestHuman = latest ? humanizeActivity(latest) : null;
  const hasError = activities.some((a) => a.status === "error");

  return (
    <div
      className={`vsc-worklog${compact ? " is-compact" : ""}${streaming ? " is-streaming" : ""}${expanded ? " is-expanded" : ""}`}
      role="region"
      aria-label="Working log"
    >
      <button
        type="button"
        className="vsc-worklog-head"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
      >
        <div className="vsc-worklog-head-left">
          <span className={`vsc-worklog-status${streaming ? " is-live" : hasError ? " is-error" : " is-done"}`}>
            <Icon
              name={streaming ? "loader" : hasError ? "alert" : "check"}
              size={12}
              className={streaming ? "spin" : undefined}
            />
          </span>
          {streaming ? (
            <span className="vsc-worklog-title vsc-shimmer-text">
              {latestHuman ? `${latestHuman.verb}…` : `${agentName} working…`}
            </span>
          ) : (
            <span className="vsc-worklog-title">
              Completed · {activities.length} step{activities.length === 1 ? "" : "s"}
            </span>
          )}
          {streaming && latestHuman?.detail ? (
            <span className="vsc-worklog-live-detail mono">{latestHuman.detail}</span>
          ) : null}
        </div>
        <span className="vsc-worklog-toggle">
          {expanded ? "Hide" : "Inspect"}
          <Icon name="chevron" size={12} className={`vsc-chevron${expanded ? " is-open" : ""}`} />
        </span>
      </button>

      {expanded ? (
        <ol className="vsc-worklog-list">
          {activities.map((step) => {
            const { verb, detail } = humanizeActivity(step);
            const stateClass =
              step.status === "error"
                ? " is-error"
                : step.status === "pending"
                  ? " is-pending"
                  : step.status === "running"
                    ? " is-running"
                    : " is-done";
            return (
              <li key={step.id} className={`vsc-worklog-row${stateClass}`}>
                <span className="vsc-worklog-node">
                  <Icon
                    name={step.status === "running" ? "loader" : activityGlyph(step.icon)}
                    size={11}
                    className={step.status === "running" ? "spin" : undefined}
                  />
                </span>
                <div className="vsc-worklog-row-main">
                  <span className="vsc-worklog-verb">{verb}</span>
                  {detail ? <span className="vsc-worklog-detail mono">{detail}</span> : null}
                </div>
              </li>
            );
          })}
          {streaming ? (
            <li className="vsc-worklog-row is-running">
              <span className="vsc-worklog-node">
                <Icon name="loader" size={11} className="spin" />
              </span>
              <div className="vsc-worklog-row-main">
                <span className="vsc-worklog-verb vsc-shimmer-text">Synthesizing grounded results…</span>
              </div>
            </li>
          ) : null}
        </ol>
      ) : null}
    </div>
  );
}

function logLevelPill(level: string) {
  const u = level.toUpperCase();
  if (u === "ERROR" || u === "FATAL" || u === "CRITICAL") return "pill-coral";
  if (u === "WARN" || u === "WARNING") return "pill-yellow";
  return "pill-pfizer";
}

export function DqlResultCard({ data, title }: { data: DqlResultData; title: string }) {
  const [copied, setCopied] = useState(false);

  function copyDql() {
    void navigator.clipboard?.writeText(data.dql || "");
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  function exportCsv() {
    const cols = data.columns.length ? data.columns : Object.keys(data.records[0] ?? {});
    if (!cols.length) return;
    const lines = [
      cols.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(","),
      ...data.records.map((r) => cols.map((c) => `"${String(r[c] ?? "").replace(/"/g, '""')}"`).join(",")),
    ];
    const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "dynatrace-dql-results.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const cols = data.columns.length ? data.columns : Object.keys(data.records[0] ?? {});

  return (
    <div className="dql-card">
      <div className="fmt-block-head">
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span className="fmt-lang-pill mono">DYNATRACE DQL</span>
          <span style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-deep)" }}>{title}</span>
          <span className="pill pill-neutral" style={{ fontSize: 10.5, padding: "2px 8px" }}>
            {data.row_count} record{data.row_count === 1 ? "" : "s"}
          </span>
        </div>
        <div style={{ display: "inline-flex", gap: 6 }}>
          <button type="button" className="fmt-copy-btn" onClick={copyDql}>
            <Icon name={copied ? "check" : "copy"} size={12} /> {copied ? "Copied DQL" : "Copy DQL"}
          </button>
          {data.records.length > 0 ? (
            <button type="button" className="fmt-copy-btn" onClick={exportCsv}>
              <Icon name="download" size={12} /> Export CSV
            </button>
          ) : null}
        </div>
      </div>

      <pre className="dql-query-pre">{data.dql}</pre>

      {data.records.length > 0 && cols.length > 0 ? (
        <div className="data-table-wrap" style={{ maxHeight: 320, overflowY: "auto" }}>
          <table className="data-table">
            <thead>
              <tr>
                {cols.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.records.slice(0, 50).map((row, idx) => (
                <tr key={idx}>
                  {cols.map((c) => {
                    const val = String(row[c] ?? "—");
                    if (c === "level" || c === "loglevel" || c === "status") {
                      return (
                        <td key={c}>
                          <span className={`pill ${logLevelPill(val)}`} style={{ fontSize: 10.5 }}>
                            {val}
                          </span>
                        </td>
                      );
                    }
                    return (
                      <td
                        key={c}
                        className={c === "timestamp" || c === "trace_id" || c === "entity_id" ? "mono" : undefined}
                        style={{
                          fontSize: c === "timestamp" || c === "trace_id" ? 11.5 : 12.5,
                          maxWidth: c === "message" ? 420 : undefined,
                          whiteSpace: c === "timestamp" || c === "trace_id" ? "nowrap" : "normal",
                        }}
                      >
                        {val}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p style={{ padding: "12px 14px", fontSize: 12.5, color: "var(--steel)" }}>
          Query executed cleanly with 0 matching log records.
        </p>
      )}
    </div>
  );
}

export function SqlResultCard({ data, title }: { data: SqlResultData; title: string }) {
  const [copied, setCopied] = useState(false);

  function copySql() {
    void navigator.clipboard?.writeText(data.sql || "");
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  function exportCsv() {
    const cols = data.columns?.length ? data.columns : Object.keys(data.records?.[0] ?? {});
    if (!cols.length || !data.records?.length) return;
    const lines = [
      cols.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(","),
      ...data.records.map((r) => cols.map((c) => `"${String(r[c] ?? "").replace(/"/g, '""')}"`).join(",")),
    ];
    const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "data-analyst-query-results.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const cols = data.columns?.length ? data.columns : Object.keys(data.records?.[0] ?? {});
  const warnings = data.warnings ?? [];

  return (
    <div className="dql-card">
      <div className="fmt-block-head">
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span className="fmt-lang-pill mono">{data.dialect || "SQL"}</span>
          <span style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-deep)" }}>{title}</span>
          {data.mode === "executed" ? (
            <span className="pill pill-success" style={{ fontSize: 10.5, padding: "2px 8px" }}>
              {data.row_count} row{data.row_count === 1 ? "" : "s"}
              {typeof data.execution_ms === "number" ? ` · ${data.execution_ms}ms` : ""}
            </span>
          ) : (
            <span className={`pill ${warnings.length ? "pill-yellow" : "pill-success"}`} style={{ fontSize: 10.5, padding: "2px 8px" }}>
              {warnings.length ? `${warnings.length} dialect note(s)` : "Dialect validated"}
            </span>
          )}
        </div>
        <div style={{ display: "inline-flex", gap: 6 }}>
          <button type="button" className="fmt-copy-btn" onClick={copySql}>
            <Icon name={copied ? "check" : "copy"} size={12} /> {copied ? "Copied SQL" : "Copy SQL"}
          </button>
          {data.records?.length > 0 ? (
            <button type="button" className="fmt-copy-btn" onClick={exportCsv}>
              <Icon name="download" size={12} /> Export CSV
            </button>
          ) : null}
        </div>
      </div>

      <pre className="dql-query-pre">{data.sql}</pre>

      {warnings.length > 0 ? (
        <div style={{ padding: "8px 14px", background: "var(--yellow-light)", borderBottom: "1px solid var(--hairline)", fontSize: 12, color: "var(--ink-deep)" }}>
          <strong>Dialect &amp; tuning notes:</strong>{" "}
          {warnings.join(" · ")}
        </div>
      ) : null}

      {data.records?.length > 0 && cols.length > 0 ? (
        <div className="data-table-wrap" style={{ maxHeight: 320, overflowY: "auto" }}>
          <table className="data-table">
            <thead>
              <tr>
                {cols.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.records.slice(0, 50).map((row, idx) => (
                <tr key={idx}>
                  {cols.map((c, ci) => (
                    <td
                      key={c}
                      className={ci === 0 || c.endsWith("_id") || c.includes("timestamp") ? "mono" : undefined}
                      style={{ fontSize: 12.5 }}
                    >
                      {row[c] === null || row[c] === undefined ? "NULL" : String(row[c])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}

export function AuthenticatedImage({ url, alt }: { url: string; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState(false);

  useEffect(() => {
    let active = true;
    let created: string | null = null;
    setErr(false);
    fetchAuthenticatedBlobUrl(url)
      .then((blobUrl) => {
        created = blobUrl;
        if (active) setSrc(blobUrl);
      })
      .catch(() => {
        if (active) setErr(true);
      });
    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [url]);

  if (err) {
    return <p style={{ padding: 20, fontSize: 13, color: "var(--steel)" }}>Could not load screenshot preview.</p>;
  }
  if (!src) {
    return (
      <div style={{ padding: 32, display: "flex", alignItems: "center", justifyContent: "center", gap: 8, color: "var(--steel)" }}>
        <Icon name="loader" size={16} className="spin" /> Loading live screenshot…
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={alt}
      style={{ width: "100%", height: "auto", display: "block", borderRadius: "0 0 12px 12px" }}
    />
  );
}

export function UserAttachmentsStrip({ attachments }: { attachments?: ChatAttachment[] }) {
  if (!attachments || attachments.length === 0) return null;
  return (
    <div className="chat-bubble-attachments">
      {attachments.map((att) => {
        const isImg = att.is_image || att.mime_type.startsWith("image/");
        return isImg ? (
          <div key={att.id} className="chat-bubble-img-card">
            <AuthenticatedImage url={att.preview_url} alt={att.filename} />
            <div className="chat-bubble-img-foot">
              <span className="mono">{att.filename}</span>
              <button
                type="button"
                className="fmt-copy-btn"
                style={{ height: 22, padding: "0 7px", fontSize: 10.5 }}
                onClick={() => void downloadAuthenticatedFile(att.download_url, att.filename)}
              >
                <Icon name="download" size={11} />
              </button>
            </div>
          </div>
        ) : (
          <button
            key={att.id}
            type="button"
            className="composer-att-chip"
            style={{ cursor: "pointer" }}
            onClick={() => void downloadAuthenticatedFile(att.download_url, att.filename)}
            title={`Download ${att.filename}`}
          >
            <Icon name="file" size={12} />
            <span className="composer-att-name mono">{att.filename}</span>
            <small style={{ color: "var(--steel)", fontSize: 10.5 }}>{formatBytes(att.size_bytes)}</small>
          </button>
        );
      })}
    </div>
  );
}

export function BrowserFrameViewer({ frames }: { frames: BrowserFrameData[] }) {
  const [selectedIdx, setSelectedIdx] = useState(frames.length - 1);
  const safeIdx = Math.min(Math.max(0, selectedIdx), frames.length - 1);
  const current = frames[safeIdx];

  useEffect(() => {
    setSelectedIdx(frames.length - 1);
  }, [frames.length]);

  if (!current) return null;

  const hasErrors = current.console_errors.length > 0 || current.failed_requests.length > 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {frames.length > 1 ? (
        <div className="pill-tabs">
          {frames.map((f, idx) => (
            <button
              key={`${f.step}-${f.file.id}`}
              type="button"
              className="pill-tab"
              style={{ height: 28, padding: "0 11px", fontSize: 12 }}
              aria-pressed={safeIdx === idx}
              onClick={() => setSelectedIdx(idx)}
            >
              Step {f.step}: {f.label.slice(0, 26)}
            </button>
          ))}
        </div>
      ) : null}

      <div
        style={{
          border: "1px solid var(--hairline-strong)",
          borderRadius: "var(--r-lg)",
          overflow: "hidden",
          background: "var(--canvas)",
          boxShadow: "var(--shadow-card)",
        }}
      >
        {/* Browser Chrome Bar */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            padding: "8px 12px",
            background: "var(--surface)",
            borderBottom: "1px solid var(--hairline)",
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
            <span style={{ display: "inline-flex", gap: 5 }}>
              <i style={{ width: 9, height: 9, borderRadius: 99, background: "#ff9999", display: "inline-block" }} />
              <i style={{ width: 9, height: 9, borderRadius: 99, background: "#ffd02f", display: "inline-block" }} />
              <i style={{ width: 9, height: 9, borderRadius: 99, background: "#00a86b", display: "inline-block" }} />
            </span>
            <span
              className="mono"
              style={{
                flex: 1,
                minWidth: 0,
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
                padding: "4px 10px",
                borderRadius: "var(--r-full)",
                background: "var(--canvas)",
                border: "1px solid var(--hairline)",
                fontSize: 11.5,
                color: "var(--ink)",
              }}
            >
              {current.url}
            </span>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className={`pill ${hasErrors ? "pill-coral" : "pill-success"}`} style={{ fontSize: 11 }}>
              {hasErrors
                ? `${current.console_errors.length + current.failed_requests.length} issue(s)`
                : "Clean render"}
            </span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              style={{ height: 28, padding: "0 10px", fontSize: 12 }}
              onClick={() => void downloadAuthenticatedFile(current.file.download_url, current.file.filename)}
            >
              <Icon name="download" size={12} /> PNG
            </button>
          </div>
        </div>

        <AuthenticatedImage url={current.file.preview_url} alt={current.label} />
      </div>

      {hasErrors ? (
        <div className="pill pill-coral" style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal", display: "block" }}>
          <strong>Detected page issues:</strong>{" "}
          {[...current.console_errors, ...current.failed_requests].slice(0, 4).join(" · ")}
        </div>
      ) : null}
    </div>
  );
}

export function SessionFileRow({ file }: { file: SessionFile }) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewText, setPreviewText] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const isImage = file.mime_type.startsWith("image/");

  async function togglePreview() {
    if (previewOpen) {
      setPreviewOpen(false);
      return;
    }
    setPreviewOpen(true);
    if (!isImage && previewText === null) {
      setLoading(true);
      try {
        const text = await fetchAuthenticatedText(file.preview_url);
        setPreviewText(text);
      } catch {
        setPreviewText("Could not load file preview.");
      } finally {
        setLoading(false);
      }
    }
  }

  return (
    <div className="board-card" style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
          <span className="tile-icon" style={{ width: 36, height: 36 }}>
            <Icon name={isImage ? "activity" : "file"} size={16} />
          </span>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <strong className="mono" style={{ fontSize: 13.5, color: "var(--ink-deep)" }}>
                {file.filename}
              </strong>
              <span className="pill pill-neutral" style={{ fontSize: 10.5, padding: "2px 8px" }}>
                {formatBytes(file.size_bytes)}
              </span>
              <span
                className={`pill ${
                  file.source === "browser" ? "pill-teal" : file.source === "script" ? "pill-yellow" : "pill-pfizer"
                }`}
                style={{ fontSize: 10.5, padding: "2px 8px" }}
              >
                {file.source}
              </span>
            </div>
            {file.description ? (
              <small style={{ color: "var(--steel)", display: "block", marginTop: 2 }}>{file.description}</small>
            ) : null}
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void togglePreview()}>
            {previewOpen ? "Hide preview" : "Preview"}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            title="Share with a user, whole team, or globally in Library"
            onClick={() => setShareOpen(true)}
          >
            <Icon name="share" size={13} /> Share
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => void downloadAuthenticatedFile(file.download_url, file.filename)}
          >
            <Icon name="download" size={14} /> Download
          </button>
        </div>
      </div>

      <ShareResourceModal open={shareOpen} onClose={() => setShareOpen(false)} file={file} />

      {previewOpen ? (
        <div className="tab-panel-enter" style={{ borderTop: "1px solid var(--hairline-soft)", paddingTop: 12 }}>
          {isImage ? (
            <div style={{ border: "1px solid var(--hairline)", borderRadius: "var(--r-md)", overflow: "hidden" }}>
              <AuthenticatedImage url={file.preview_url} alt={file.filename} />
            </div>
          ) : loading ? (
            <p style={{ fontSize: 13, color: "var(--steel)" }}>Loading preview…</p>
          ) : file.filename.endsWith(".md") && previewText ? (
            <Suspense fallback={<pre className="approval-payload">{previewText}</pre>}>
              <MarkdownBody content={previewText} />
            </Suspense>
          ) : (
            <pre className="approval-payload" style={{ maxHeight: 340 }}>
              {previewText}
            </pre>
          )}
        </div>
      ) : null}
    </div>
  );
}

export function ApprovalBanner({
  action,
  disabled,
  onDecide,
}: {
  action: PendingAction;
  disabled: boolean;
  onDecide: (actionId: number, decision: ApprovalDecision, comment: string) => void;
}) {
  const [comment, setComment] = useState("");
  const isPending = action.status === "pending";
  const statusClass =
    action.status === "approved"
      ? " is-approved"
      : action.status === "rejected"
        ? " is-rejected"
        : "";
  const isPython = action.tool === "run_python_script";
  const isShell = action.tool === "run_shell_command";
  const isWfGate = action.tool === "workflow_gate";
  const isWfInput = isWfGate && String(action.arguments?.gate_mode || "") === "input";
  const shellName = typeof action.arguments.shell === "string" ? action.arguments.shell : "bash";

  const heading = isPending
    ? isWfInput
      ? "Workflow paused — user input required to continue"
      : isWfGate
        ? "Workflow approval gate — human sign-off required"
        : isShell
          ? `Approval required before running sandboxed ${shellName} command`
          : isPython
            ? "Approval required before running sandboxed Python script"
            : "Approval required before ServiceNow write"
    : `Action ${action.status}`;

  const payloadText =
    isShell && typeof action.arguments.command === "string"
      ? action.arguments.command
      : isPython && typeof action.arguments.code === "string"
        ? action.arguments.code
        : JSON.stringify(action.arguments, null, 2);

  return (
    <div className={`approval-card${statusClass}`}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, fontWeight: 700, color: "var(--ink-deep)" }}>
          <Icon name={isShell || isPython ? "terminal" : "shield"} size={15} />
          {heading}
        </span>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          {action.agent ? (
            <span className="pill pill-pfizer" style={{ fontSize: 10.5 }}>
              {action.agent}
            </span>
          ) : null}
          <span className="pill pill-neutral mono" style={{ fontSize: 11 }}>
            {isShell ? `${action.tool} (${shellName})` : action.tool}
          </span>
        </div>
      </div>

      <div style={{ fontSize: 14, fontWeight: 600, color: "var(--ink-deep)" }}>{action.summary}</div>

      <pre className="approval-payload">{payloadText}</pre>

      {isShell || isPython ? (
        <div style={{ fontSize: 11.5, color: "var(--slate)", display: "flex", alignItems: "center", gap: 6 }}>
          <Icon name="shield" size={13} />
          Runs inside an isolated session sandbox folder. Destructive commands are always blocked.
        </div>
      ) : null}

      {isPending ? (
        <>
          <input
            className="input"
            style={{ height: 36, fontSize: 13 }}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Optional reviewer note for audit log…"
            disabled={disabled}
          />
          <div className="approval-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={disabled}
              onClick={() => onDecide(action.id, "allow_once", comment)}
            >
              <Icon name="check" size={14} /> Allow Once
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={disabled}
              onClick={() => onDecide(action.id, "allow_session", comment)}
              title="Auto-approve non-destructive calls to this tool for the rest of this conversation"
            >
              <Icon name="shield" size={14} /> Allow for Session
            </button>
            <button
              type="button"
              className="btn btn-danger btn-sm"
              disabled={disabled}
              onClick={() => onDecide(action.id, "reject", comment)}
            >
              <Icon name="close" size={14} /> Reject
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}

function buildEvidenceRows(turn: ActiveTurnView): { headers: string[]; rows: string[][] } {
  const sqlArtifact = turn.artifacts.find((a) => a.kind === "sql_result");
  if (sqlArtifact && sqlArtifact.data) {
    const s = sqlArtifact.data as SqlResultData;
    const cols = s.columns?.length ? s.columns : Object.keys(s.records?.[0] ?? {});
    if (cols.length && s.records?.length) {
      return {
        headers: cols,
        rows: s.records.slice(0, 50).map((r) => cols.map((c) => (r[c] === null || r[c] === undefined ? "NULL" : String(r[c])))),
      };
    }
  }
  const dqlArtifact = turn.artifacts.find((a) => a.kind === "dql_result");
  if (dqlArtifact && dqlArtifact.data) {
    const d = dqlArtifact.data as DqlResultData;
    const cols = d.columns?.length ? d.columns : Object.keys(d.records?.[0] ?? {});
    if (cols.length && d.records?.length) {
      return {
        headers: cols,
        rows: d.records.slice(0, 50).map((r) => cols.map((c) => String(r[c] ?? "—"))),
      };
    }
  }
  const incArtifact = turn.artifacts.find((a) => a.kind === "incidents");
  if (incArtifact) {
    const items = (incArtifact.data as Array<{ number: string; short_description: string; priority: string; state: string; assigned_to?: string }>) ?? [];
    if (items.length) {
      return {
        headers: ["Incident", "Summary", "Priority", "State", "Assignee"],
        rows: items.map((r) => [r.number, r.short_description, r.priority, r.state, r.assigned_to || "Unassigned"]),
      };
    }
  }
  const probArtifact = turn.artifacts.find((a) => a.kind === "problems");
  if (probArtifact) {
    const items = (probArtifact.data as Array<{ display_id: string; title: string; severity: string; status: string; root_cause?: string }>) ?? [];
    if (items.length) {
      return {
        headers: ["Problem", "Title", "Severity", "Status", "Root Cause"],
        rows: items.map((p) => [p.display_id, p.title, p.severity, p.status, p.root_cause || "—"]),
      };
    }
  }
  const recArtifact = turn.artifacts.find((a) => a.kind === "record");
  if (recArtifact) {
    const rec = recArtifact.data as Record<string, unknown>;
    const entries: string[][] = [];
    for (const [k, v] of Object.entries(rec)) {
      if (v && typeof v !== "object") entries.push([k.replace(/_/g, " "), String(v)]);
    }
    if (entries.length) {
      return { headers: ["Field", "Value"], rows: entries.slice(0, 10) };
    }
  }
  return {
    headers: ["Signal", "Finding"],
    rows: [
      ["Active Agent", turn.agent || "Prime"],
      ["Skill Tier", turn.skill],
      ["Copilot Mode", turn.mode],
      ["Tools Called", turn.toolTrace.length ? turn.toolTrace.map((t) => `${t.source}:${t.tool}`).join(", ") : "None (direct guidance)"],
      ["Generated Files", `${turn.files.length}`],
    ],
  };
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function buildStandaloneHtmlReport(turn: ActiveTurnView, tableData: { headers: string[]; rows: string[][] }): string {
  const title = escapeHtml(turn.prompt);
  const metaLine = escapeHtml(`${turn.agent || "Prime"} · ${turn.mode} · ${turn.skill}`);
  const bodyPre = escapeHtml(turn.content || "");
  const tableHtml = tableData.rows.length
    ? `<h2>Structured Evidence</h2><table><thead><tr>${tableData.headers
        .map((h) => `<th>${escapeHtml(h)}</th>`)
        .join("")}</tr></thead><tbody>${tableData.rows
        .map((r) => `<tr>${r.map((c) => `<td>${escapeHtml(c)}</td>`).join("")}</tr>`)
        .join("")}</tbody></table>`
    : "";

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>${title} — Pfizer Optimus Report</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #050038; background: #f6f8fc; margin: 0; padding: 32px; }
  .sheet { max-width: 920px; margin: 0 auto; background: #fff; border: 1px solid #d9e0f2; border-radius: 16px; padding: 28px 32px; box-shadow: 0 12px 30px rgba(5,0,56,0.08); }
  .eyebrow { font-size: 11px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #0000c9; }
  h1 { font-size: 22px; margin: 6px 0 16px; color: #050038; }
  h2 { font-size: 15px; margin: 22px 0 10px; color: #050038; }
  pre { background: #f8faff; border: 1px solid #e1e6f4; border-radius: 10px; padding: 14px 16px; white-space: pre-wrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; line-height: 1.55; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 8px; }
  th, td { border: 1px solid #dce3f3; padding: 8px 10px; text-align: left; }
  th { background: #f2f5fd; font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: #4a5272; }
</style>
</head>
<body>
  <div class="sheet">
    <div class="eyebrow">PFIZER DIGITAL · OPTIMUS · ${metaLine}</div>
    <h1>${title}</h1>
    <pre>${bodyPre}</pre>
    ${tableHtml}
  </div>
</body>
</html>`;
}

function VisualizationStage({
  file,
  visualType,
  refreshKey = 0,
  streaming,
  verified,
  onRequestVisualization,
}: {
  file: SessionFile | null;
  visualType?: string;
  refreshKey?: number;
  streaming: boolean;
  verified?: boolean;
  onRequestVisualization?: () => void;
}) {
  const [html, setHtml] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const [fullscreen, setFullscreen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFullscreen(false);
    };
    const onMsg = (e: MessageEvent) => {
      if (e.data && typeof e.data === "object" && (e.data as { type?: string }).type === "optimus-exit-fullscreen") {
        setFullscreen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("message", onMsg);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("message", onMsg);
    };
  }, [fullscreen]);

  useEffect(() => {
    if (!file) {
      setHtml(null);
      setError(null);
      return;
    }
    let alive = true;
    setLoading(true);
    setError(null);
    fetchAuthenticatedText(file.preview_url)
      .then((text) => {
        if (!alive) return;
        setHtml(text);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setError(err instanceof Error ? err.message : "Could not load visualization.");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [file?.id, file?.size_bytes, file?.preview_url, refreshKey, reloadTick]);

  if (!file) {
    return (
      <div className="visualize-empty-card">
        <div className="visualize-empty-orb" aria-hidden="true">
          <Icon name="layout" size={26} />
        </div>
        <div className="visualize-empty-kicker">VISUALIZER AGENT · INTERACTIVE STUDIO</div>
        <h3 className="visualize-empty-title">Visualize This Solution</h3>
        <p className="visualize-empty-desc">
          Transform this solution into an interactive, animated visual tailored to your workflow — complete with Pfizer
          Light &amp; Dark mode, zoom controls, and SVG export.
        </p>

        <div className="visualize-style-pills" aria-label="Supported visual styles">
          <span className="pill pill-pfizer">Sequence Diagram</span>
          <span className="pill pill-teal">Decision Flowchart</span>
          <span className="pill pill-neutral">Animated Infographic</span>
          <span className="pill pill-neutral">Let Prime Decide</span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", justifyContent: "center" }}>
          <button
            type="button"
            className="btn btn-primary"
            disabled={streaming || !onRequestVisualization}
            onClick={() => onRequestVisualization?.()}
          >
            {streaming ? (
              <>
                <Icon name="loader" size={15} className="spin" /> Visualizer Agent working…
              </>
            ) : (
              <>
                <Icon name="sparkle" size={15} /> Generate Visualization
              </>
            )}
          </button>
        </div>

        <small className="visualize-empty-hint">
          Clicking <strong>Generate Visualization</strong> opens the Visualizer Agent in the Command Center Copilot
          sidebar so you can choose a diagram style, describe your own visual, or let Prime pick the best fit.
        </small>
      </div>
    );
  }

  const labelMap: Record<string, string> = {
    sequence: "Sequence Diagram",
    flowchart: "Flowchart",
    infographic: "Animated Infographic",
    architecture: "Architecture Diagram",
    timeline: "Timeline Flow",
  };
  const typeLabel = (visualType && labelMap[visualType]) || "Interactive Visual";

  const liveView = (
    <div className={`visualize-live-wrap${fullscreen ? " is-fullscreen" : ""}`}>
      <div className="visualize-live-bar">
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flexWrap: "wrap" }}>
          <span className="pill pill-pfizer" style={{ fontSize: 11 }}>
            <Icon name="sparkle" size={11} /> {typeLabel}
          </span>
          <span className="mono" style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-deep)" }}>
            {file.filename}
          </span>
          {verified ? (
            <span className="pill pill-success" style={{ fontSize: 10.5 }}>
              <Icon name="check" size={11} /> Verified
            </span>
          ) : null}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          {onRequestVisualization ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              style={{ height: 30, fontSize: 12 }}
              disabled={streaming}
              onClick={() => {
                setFullscreen(false);
                onRequestVisualization();
              }}
            >
              <Icon name="sparkle" size={13} /> Change Visual
            </button>
          ) : null}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ height: 30, padding: "0 10px", fontSize: 12 }}
            onClick={() => setReloadTick((n) => n + 1)}
            title="Reload interactive visualization"
          >
            <Icon name="refresh" size={13} />
          </button>
          <button
            type="button"
            className={fullscreen ? "btn btn-primary btn-sm preview-exit-fs-btn" : "btn btn-secondary btn-sm"}
            style={{ height: 30, padding: "0 10px", fontSize: 12 }}
            onClick={() => setFullscreen((f) => !f)}
            title={fullscreen ? "Exit fullscreen (Esc)" : "Fullscreen"}
            aria-label={fullscreen ? "Exit fullscreen" : "Fullscreen"}
          >
            <Icon name={fullscreen ? "close" : "maximize"} size={13} />
            {fullscreen ? (
              <>
                <span>Exit Fullscreen</span>
                <kbd className="preview-kbd">Esc</kbd>
              </>
            ) : null}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ height: 30, padding: "0 10px", fontSize: 12 }}
            onClick={() => setShareOpen(true)}
            title="Share this visualization with a user, team, or globally in Library"
          >
            <Icon name="share" size={13} /> Share
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ height: 30, padding: "0 10px", fontSize: 12 }}
            onClick={() => void downloadAuthenticatedFile(file.download_url, file.filename)}
          >
            <Icon name="download" size={13} /> HTML
          </button>
        </div>
      </div>

      <div className="visualize-live-stage">
        {loading && !html ? (
          <div style={{ padding: 32, display: "flex", alignItems: "center", justifyContent: "center", gap: 10, color: "var(--slate)" }}>
            <Icon name="loader" size={16} className="spin" /> Loading interactive visualization…
          </div>
        ) : error ? (
          <div style={{ padding: 24, color: "var(--coral-dark)", fontSize: 13 }}>{error}</div>
        ) : html ? (
          <iframe
            key={`${file.id}-${file.size_bytes}-${refreshKey}-${reloadTick}`}
            title={file.filename}
            className="visualize-live-iframe"
            sandbox="allow-scripts allow-same-origin allow-downloads"
            srcDoc={html}
          />
        ) : null}
      </div>
    </div>
  );

  if (fullscreen && typeof document !== "undefined") {
    return (
      <>
        {createPortal(
          <div className="visualize-fullscreen-backdrop" role="dialog" aria-modal="true" aria-label={file.filename}>
            {liveView}
          </div>,
          document.body,
        )}
        <ShareResourceModal
          open={shareOpen}
          onClose={() => setShareOpen(false)}
          file={file}
          resourceType="visualization"
        />
      </>
    );
  }
  return (
    <>
      {liveView}
      <ShareResourceModal
        open={shareOpen}
        onClose={() => setShareOpen(false)}
        file={file}
        resourceType="visualization"
      />
    </>
  );
}

export function ResultView({
  turn,
  fallbackMetric,
  unconfiguredNotice,
  onConfigureNotice,
  pinned,
  onTogglePin,
  onStartOver,
  onDecideAction,
  visualizationFile,
  visualizationType,
  visualRefreshKey = 0,
  requestedTab,
  requestedTabSeq = 0,
  onTabChange,
  onRequestVisualization,
}: {
  turn: ActiveTurnView;
  fallbackMetric?: MetricSeries | null;
  unconfiguredNotice?: string;
  onConfigureNotice?: () => void;
  pinned: boolean;
  onTogglePin?: () => void;
  onStartOver: () => void;
  onDecideAction: (actionId: number, decision: ApprovalDecision, comment: string) => void;
  visualizationFile?: SessionFile | null;
  visualizationType?: string;
  visualRefreshKey?: number;
  requestedTab?: ResultTab | null;
  requestedTabSeq?: number;
  onTabChange?: (tab: ResultTab) => void;
  onRequestVisualization?: (turn: ActiveTurnView) => void;
}) {
  const [tab, setTab] = useState<ResultTab>("Solution Overview");
  const [copiedAll, setCopiedAll] = useState(false);

  useEffect(() => {
    if (requestedTab && requestedTabSeq > 0) {
      setTab(requestedTab);
    }
  }, [requestedTab, requestedTabSeq]);

  function selectTab(next: ResultTab) {
    setTab(next);
    onTabChange?.(next);
  }

  const metricArtifact = turn.artifacts.find((a) => a.kind === "metrics")?.data as MetricSeries | undefined;
  const chartSeries = metricArtifact ?? fallbackMetric ?? null;
  const dqlArtifacts = turn.artifacts.filter((a) => a.kind === "dql_result");
  const sqlArtifacts = turn.artifacts.filter((a) => a.kind === "sql_result");
  const browserFrames = turn.artifacts
    .filter((a) => a.kind === "browser_frame")
    .map((a) => a.data as BrowserFrameData);

  // Merge real solution files from API and turn artifacts (NEVER synthesize a default .md file!)
  const extractArtifactFile = (data: unknown): SessionFile | null => {
    if (!data || typeof data !== "object") return null;
    const rec = data as Record<string, unknown>;
    const candidate = (rec.file && typeof rec.file === "object" ? rec.file : rec) as Partial<SessionFile>;
    if (typeof candidate.id === "number" && typeof candidate.preview_url === "string") {
      return candidate as SessionFile;
    }
    return null;
  };
  const fileMap = new Map<number, SessionFile>();
  for (const f of turn.files) fileMap.set(f.id, f);
  for (const art of turn.artifacts) {
    if ((art.kind === "file" || art.kind === "html_preview") && art.data) {
      const sf = extractArtifactFile(art.data);
      if (sf) fileMap.set(sf.id, sf);
    } else if (art.kind === "browser_frame" && art.data) {
      const bf = art.data as BrowserFrameData;
      if (bf.file?.id) fileMap.set(bf.file.id, bf.file);
    }
  }
  const solutionFiles = Array.from(fileMap.values()).filter(
    (f) => f.filename !== "operations-summary.md",
  );
  const downloadableNonImageFiles = solutionFiles.filter((f) => !f.mime_type.startsWith("image/"));

  // Resolve visualization HTML file from turn artifacts or passed conversation-level visualizationFile
  const turnVisArt = [...turn.artifacts]
    .reverse()
    .find(
      (a) =>
        a.kind === "html_preview" &&
        a.data &&
        (((a.data as Record<string, unknown>).category === "visualization") ||
          String((a.data as Record<string, unknown>).filename || "").toLowerCase().includes("visual")),
    );
  const turnHtmlArt = [...turn.artifacts]
    .reverse()
    .find((a) => a.kind === "html_preview" && a.data);
  const resolvedVisualArt = turnVisArt ?? turnHtmlArt;
  const activeVisualFile: SessionFile | null =
    extractArtifactFile(resolvedVisualArt?.data) ?? visualizationFile ?? null;
  const activeVisualType =
    (resolvedVisualArt?.data as { visual_type?: string } | undefined)?.visual_type ?? visualizationType;
  const visualVerified = Boolean(
    activeVisualFile &&
      browserFrames.some(
        (bf) =>
          bf.console_errors.length === 0 &&
          bf.failed_requests.length === 0 &&
          (bf.url.includes(activeVisualFile.filename) || bf.label.includes(activeVisualFile.filename)),
      ),
  );

  // Only show structured evidence table in Human in loop when real record/SQL/DQL artifacts exist
  const hasRealEvidence = turn.artifacts.some((a) =>
    ["sql_result", "dql_result", "incidents", "problems", "record"].includes(a.kind),
  );
  const tableData = buildEvidenceRows(turn);
  const agentLabel = turn.agent || "Prime";
  const pendingActions = turn.actions.filter((a) => a.status === "pending");
  const resolvedActions = turn.actions.filter((a) => a.status !== "pending");
  const hilStepCount = turn.activities.length + turn.toolTrace.length;

  function copyFullOutput() {
    if (!turn.content) return;
    void navigator.clipboard?.writeText(turn.content);
    setCopiedAll(true);
    window.setTimeout(() => setCopiedAll(false), 1600);
  }

  function exportHtmlReport() {
    const html = buildStandaloneHtmlReport(turn, tableData);
    const url = URL.createObjectURL(new Blob([html], { type: "text/html;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "optimus-solution.html";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <div className="tab-panel-enter" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Top action bar: Start over + Skill + Pin */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onStartOver}>
          <Icon name="back" size={15} /> Start over
        </button>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span className="pill pill-pfizer">{turn.skill}</span>
          {onTogglePin ? (
            <button
              type="button"
              className={`btn-icon${pinned ? " is-active" : ""}`}
              onClick={onTogglePin}
              aria-pressed={pinned}
              aria-label={pinned ? "Unpin conversation" : "Pin conversation"}
              title={pinned ? "Unpin" : "Pin to Pinned tab"}
            >
              <Icon name="pin" size={15} />
            </button>
          ) : null}
        </div>
      </div>

      {/* Banner when Team or App is not configured */}
      {unconfiguredNotice && onConfigureNotice ? (
        <div className="result-banner">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span className="tile-icon" style={{ width: 34, height: 34 }}>
              <Icon name="sliders" size={16} />
            </span>
            <div>
              <strong style={{ display: "block", fontSize: 13.5, color: "var(--ink-deep)" }}>
                {unconfiguredNotice}
              </strong>
              <small style={{ fontSize: 12, color: "var(--slate)" }}>
                Answering with Global Public Skill. Configure a team &amp; app to unlock App Skill priority.
              </small>
            </div>
          </div>
          <button type="button" className="btn btn-primary btn-sm" onClick={onConfigureNotice}>
            Configure <Icon name="arrow" size={14} />
          </button>
        </div>
      ) : null}

      {/* Clean Solution Header (execution trace, TODO plan & worklog live neatly inside "Human in loop") */}
      <div style={{ display: "flex", alignItems: "flex-start", gap: 12 }}>
        <span className="tile-icon" style={{ width: 42, height: 42, borderRadius: "var(--r-lg)" }}>
          <Icon
            name={
              turn.agentSlug === "visualizer"
                ? "layout"
                : turn.agentSlug === "data-analyst"
                  ? "database"
                  : turn.agentSlug === "analyzer"
                    ? "activity"
                    : turn.agentSlug === "itsm"
                      ? "ticket"
                      : turn.agentSlug === "browser"
                        ? "globe"
                        : "star"
            }
            size={18}
          />
        </span>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="eyebrow">
            <span className="eyebrow-dot" />
            {turn.agentSlug === "prime" || !turn.agentSlug ? "★ " : ""}
            {agentLabel.toUpperCase()} · {turn.mode.toUpperCase()} SOLUTION
          </div>
          <h1 style={{ fontSize: 21, fontWeight: 700, marginTop: 2, lineHeight: 1.25, overflowWrap: "anywhere" }}>
            {turn.prompt}
          </h1>
          {turn.streaming ? (
            <button
              type="button"
              className="hil-live-pill"
              onClick={() => selectTab("Human in loop")}
              title="Inspect live plan, tools, and execution steps"
            >
              <Icon name="loader" size={12} className="spin" />
              <span>
                {turn.activities.length
                  ? humanizeActivity(turn.activities[turn.activities.length - 1]).verb
                  : `${agentLabel} working`}
                …
              </span>
              {turn.todo && turn.todo.total > 0 ? (
                <span className="hil-live-pill-meta">
                  Plan {turn.todo.completed}/{turn.todo.total}
                </span>
              ) : null}
              <span className="hil-live-pill-link">Human in loop →</span>
            </button>
          ) : null}
        </div>
      </div>

      {/* Pending Human-in-the-loop Approval Cards always surface immediately */}
      {pendingActions.map((act) => (
        <ApprovalBanner
          key={act.id}
          action={act}
          disabled={turn.streaming}
          onDecide={onDecideAction}
        />
      ))}

      {turn.error ? (
        <div className="pill pill-coral" style={{ borderRadius: "var(--r-md)", padding: "10px 14px", whiteSpace: "normal" }}>
          <Icon name="alert" size={15} /> {turn.error}
        </div>
      ) : null}

      {/* Solution-Oriented Tabs: Solution Overview | Human in loop | Visualize | Browser | Files */}
      <section className="board-card" aria-label="Solution workspace">
        <div className="board-toolbar">
          <div className="pill-tabs" role="tablist" aria-label="Solution sections">
            {RESULT_TABS.map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                className="pill-tab"
                style={{ height: 31, padding: "0 13px", fontSize: 12.5 }}
                aria-selected={tab === t}
                aria-pressed={tab === t}
                onClick={() => selectTab(t)}
              >
                {t === "Visualize" ? <Icon name="sparkle" size={12} /> : null}
                {t}
                {t === "Human in loop" && turn.todo && turn.todo.total > 0 ? (
                  <span className="tab-count">
                    {turn.todo.completed}/{turn.todo.total}
                  </span>
                ) : t === "Human in loop" && hilStepCount > 0 ? (
                  <span className="tab-count">{turn.activities.length || turn.toolTrace.length}</span>
                ) : null}
                {t === "Visualize" && activeVisualFile ? (
                  <span className="tab-dot-ready" aria-label="Visualization ready" />
                ) : null}
                {t === "Browser" && browserFrames.length > 0 ? (
                  <span className="tab-count">{browserFrames.length}</span>
                ) : null}
                {t === "Files" && solutionFiles.length > 0 ? (
                  <span className="tab-count">{solutionFiles.length}</span>
                ) : null}
              </button>
            ))}
          </div>

          <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            {turn.streaming ? (
              <span className="pill pill-pfizer" style={{ fontSize: 11.5 }}>
                <Icon name="loader" size={12} className="spin" /> Preparing solution…
              </span>
            ) : turn.content ? (
              <>
                <button type="button" className="fmt-copy-btn" onClick={copyFullOutput}>
                  <Icon name={copiedAll ? "check" : "copy"} size={12} /> {copiedAll ? "Copied" : "Copy output"}
                </button>
                <button type="button" className="fmt-copy-btn" onClick={exportHtmlReport}>
                  <Icon name="layout" size={12} /> Export HTML
                </button>
              </>
            ) : null}
          </div>
        </div>

        <div key={tab} className="tab-panel-enter" style={{ padding: 20, display: "flex", flexDirection: "column", gap: 16 }}>
          {/* TAB 1: SOLUTION OVERVIEW — focused purely on the actionable formatted solution */}
          {tab === "Solution Overview" ? (
            <>
              {turn.workflowSteps && turn.workflowSteps.length > 0 ? (
                <div className="wf-progress-strip" aria-label="Workflow execution steps">
                  {turn.workflowSteps.map((st, idx) => (
                    <span key={`${st.node_id}-${idx}`} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      {idx > 0 ? <span className="wf-progress-arrow">→</span> : null}
                      <span
                        className={`wf-progress-pill is-${
                          st.status === "done" || st.status === "completed"
                            ? "done"
                            : st.status === "running"
                              ? "running"
                              : st.status === "approval" || st.status === "paused"
                                ? "approval"
                                : st.status === "skipped"
                                  ? "skipped"
                                  : "idle"
                        }`}
                      >
                        <Icon
                          name={
                            st.status === "running"
                              ? "loader"
                              : st.status === "done" || st.status === "completed"
                                ? "check"
                                : st.status === "approval" || st.status === "paused"
                                  ? "shield"
                                  : "sliders"
                          }
                          size={11}
                          className={st.status === "running" ? "spin" : undefined}
                        />
                        <span>{st.label}</span>
                        {st.branch_taken ? (
                          <span style={{ opacity: 0.75 }}>({st.branch_taken})</span>
                        ) : null}
                        {typeof st.duration_ms === "number" && st.duration_ms > 0 ? (
                          <span style={{ opacity: 0.7 }}>{(st.duration_ms / 1000).toFixed(1)}s</span>
                        ) : null}
                      </span>
                    </span>
                  ))}
                </div>
              ) : null}

              {turn.content ? (
                <Suspense fallback={<p>{turn.content}</p>}>
                  <MarkdownBody content={turn.content} />
                </Suspense>
              ) : turn.streaming ? (
                <div style={{ display: "flex", alignItems: "center", gap: 10, color: "var(--slate)", padding: "12px 0" }}>
                  <Icon name="loader" size={16} className="spin" />
                  {agentLabel} is assembling your formatted solution…
                </div>
              ) : pendingActions.length > 0 ? (
                <p style={{ color: "var(--slate)" }}>
                  Waiting for your approval above before executing and finalizing the solution.
                </p>
              ) : null}

              {sqlArtifacts.map((art, idx) => (
                <SqlResultCard
                  key={`sql-${idx}`}
                  data={art.data as SqlResultData}
                  title={art.title || "SQL Query Result"}
                />
              ))}
              {dqlArtifacts.map((art, idx) => (
                <DqlResultCard
                  key={`dql-${idx}`}
                  data={art.data as DqlResultData}
                  title={art.title || "Dynatrace Grail Log Query"}
                />
              ))}

              {/* Only show downloadable solution files inline when real artifacts were created */}
              {downloadableNonImageFiles.length > 0 ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8, paddingTop: 4 }}>
                  <strong style={{ fontSize: 13, color: "var(--ink-deep)" }}>Solution Artifacts</strong>
                  {downloadableNonImageFiles.map((sf) => (
                    <SessionFileRow key={sf.id} file={sf} />
                  ))}
                </div>
              ) : null}
            </>
          ) : null}

          {/* TAB 2: HUMAN IN LOOP — how AI achieved this result (tools, plan, working log, approvals, response-time chart) */}
          {tab === "Human in loop" ? (
            <div className="hil-stack">
              {/* Session auto-allow permissions */}
              {turn.sessionPermissions.length > 0 ? (
                <div className="session-perm-strip">
                  <Icon name="shield" size={13} />
                  <span>Session auto-allow active:</span>
                  {turn.sessionPermissions.map((perm) => (
                    <span key={perm} className="pill pill-success mono" style={{ fontSize: 10.5, padding: "2px 8px" }}>
                      {perm === "*" ? "All non-destructive tools" : perm}
                    </span>
                  ))}
                </div>
              ) : null}

              {/* Tools executed by agents */}
              {turn.toolTrace.length > 0 ? (
                <div className="hil-section">
                  <div className="hil-section-head">
                    <span className="hil-section-title">
                      <Icon name="sliders" size={13} /> Tools &amp; Agents Executed
                    </span>
                    <span className="pill pill-neutral" style={{ fontSize: 11 }}>
                      {turn.toolTrace.length} call{turn.toolTrace.length === 1 ? "" : "s"}
                    </span>
                  </div>
                  <div className="tool-trace-list">
                    {turn.toolTrace.map((t) => (
                      <span
                        key={t.id}
                        className={`tool-chip ${t.status === "running" ? "is-running" : t.status === "error" ? "is-error" : "is-ok"}`}
                      >
                        <Icon
                          name={t.status === "running" ? "loader" : t.status === "error" ? "alert" : "check"}
                          size={11}
                          className={t.status === "running" ? "spin" : undefined}
                        />
                        {t.agent ? `${t.agent} · ` : `${t.source} · `}
                        {t.tool}
                      </span>
                    ))}
                  </div>
                </div>
              ) : null}

              {/* Task Plan Checklist (TODO.md) */}
              <CopilotTodoCard todo={turn.todo} streaming={turn.streaming} />

              {/* Step-by-step Execution Working Log (expanded by default in Human in loop) */}
              <CopilotActivityTimeline
                activities={turn.activities}
                streaming={turn.streaming}
                agentName={agentLabel}
                defaultExpanded
              />

              {/* Approval Decisions History */}
              {resolvedActions.length > 0 ? (
                <div className="hil-section">
                  <div className="hil-section-head">
                    <span className="hil-section-title">
                      <Icon name="shield" size={13} /> Approval History
                    </span>
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {resolvedActions.map((act) => (
                      <ApprovalBanner
                        key={act.id}
                        action={act}
                        disabled
                        onDecide={onDecideAction}
                      />
                    ))}
                  </div>
                </div>
              ) : null}

              {/* Response Time / Telemetry Chart (moved from Chart tab) */}
              {chartSeries ? (
                <div className="hil-section">
                  <div className="hil-section-head">
                    <span className="hil-section-title">
                      <Icon name="activity" size={13} /> Response Time &amp; Telemetry
                    </span>
                  </div>
                  <TelemetryChart series={chartSeries} />
                </div>
              ) : null}

              {/* Grounded Evidence Table (only when real records were fetched) */}
              {hasRealEvidence && tableData.rows.length > 0 ? (
                <div className="hil-section">
                  <div className="hil-section-head">
                    <span className="hil-section-title">
                      <Icon name="database" size={13} /> Grounded Evidence Records
                    </span>
                    <span className="pill pill-neutral" style={{ fontSize: 11 }}>
                      {tableData.rows.length} row{tableData.rows.length === 1 ? "" : "s"}
                    </span>
                  </div>
                  <div className="data-table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          {tableData.headers.map((h) => (
                            <th key={h}>{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {tableData.rows.map((row, idx) => (
                          <tr key={idx}>
                            {row.map((cell, ci) => (
                              <td key={ci} className={ci === 0 ? "mono" : undefined} style={ci === 0 ? { fontWeight: 600 } : undefined}>
                                {cell}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : null}

              {!turn.toolTrace.length && !turn.activities.length && !turn.todo && !chartSeries && !resolvedActions.length ? (
                <p style={{ color: "var(--steel)", fontSize: 13.5 }}>
                  Direct guidance response — no external tools or approval gates were required for this turn.
                </p>
              ) : null}
            </div>
          ) : null}

          {/* TAB 3: VISUALIZE — MermaidJS + GSAP interactive solution visualization */}
          {tab === "Visualize" ? (
            <VisualizationStage
              file={activeVisualFile}
              visualType={activeVisualType}
              refreshKey={visualRefreshKey}
              streaming={turn.streaming}
              verified={visualVerified}
              onRequestVisualization={onRequestVisualization ? () => onRequestVisualization(turn) : undefined}
            />
          ) : null}

          {/* TAB 4: BROWSER */}
          {tab === "Browser" ? (
            browserFrames.length > 0 ? (
              <BrowserFrameViewer frames={browserFrames} />
            ) : (
              <p style={{ color: "var(--steel)", fontSize: 13.5 }}>
                No browser screenshots captured in this turn yet. Switch to <strong>Agent</strong> mode and ask Prime to
                open a URL or visually inspect a page.
              </p>
            )
          ) : null}

          {/* TAB 5: FILES — Strictly real solution files only (no synthetic .md file!) */}
          {tab === "Files" ? (
            solutionFiles.length > 0 ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {solutionFiles.map((sf) => (
                  <SessionFileRow key={sf.id} file={sf} />
                ))}
              </div>
            ) : (
              <div className="files-empty-state">
                <span className="tile-icon" style={{ width: 40, height: 40 }}>
                  <Icon name="file" size={18} />
                </span>
                <div>
                  <strong style={{ display: "block", fontSize: 14, color: "var(--ink-deep)" }}>
                    No files required for this solution
                  </strong>
                  <p style={{ fontSize: 13, color: "var(--slate)", marginTop: 4, lineHeight: 1.5 }}>
                    Files are attached automatically only when the solution produces concrete deliverables — such as{" "}
                    <span className="mono">.sql</span> scripts for data modifications, <span className="mono">.html</span>{" "}
                    dashboards or visualizations, <span className="mono">.csv</span> exports, or runnable scripts.
                  </p>
                </div>
              </div>
            )
          ) : null}
        </div>
      </section>
    </div>
  );
}
