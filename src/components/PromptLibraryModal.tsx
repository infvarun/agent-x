import { useMemo, useState } from "react";
import type { CopilotMode } from "../types";
import { Icon, type Glyph } from "./Icons";
import { Modal } from "./Modal";

export interface PromptTemplateItem {
  id: string;
  title: string;
  category:
    | "Visualizations & Decks"
    | "Incident & SRE"
    | "Data & SQL / DQL"
    | "CAB & Knowledge"
    | "Automation & Research";
  icon: Glyph;
  mode: CopilotMode;
  summary: string;
  prompt: string;
  tags: string[];
}

export const PROMPT_GALLERY: PromptTemplateItem[] = [
  {
    id: "exec-slide-deck",
    title: "Executive SLA & Reliability Deck",
    category: "Visualizations & Decks",
    icon: "layers",
    mode: "Agent",
    summary: "16:9 animated HTML slide deck with KPI cards, root-cause highlights, and quarterly action plan.",
    prompt:
      "/presentation Create an interactive 16:9 animated HTML presentation (`presentation.html`) summarizing our quarterly application reliability & SLA review with KPI metrics, MTTR trend charts, top root-cause highlights, and next-quarter action plan.",
    tags: ["HTML Deck", "Slides", "KPIs"],
  },
  {
    id: "incident-sequence-flow",
    title: "Animated Incident Sequence Diagram",
    category: "Visualizations & Decks",
    icon: "layout",
    mode: "Agent",
    summary: "Interactive animated sequence diagram illustrating detection, triage, approval, and recovery.",
    prompt:
      "/visualize Create an interactive animated sequence diagram (`solution-visual.html`) illustrating a P1 production latency incident from Dynatrace problem detection through Prime root-cause investigation, human-in-the-loop rollback approval, and verified SLA recovery.",
    tags: ["Sequence", "Interactive", "Diagram"],
  },
  {
    id: "interactive-sla-dashboard",
    title: "Interactive Operations Dashboard",
    category: "Visualizations & Decks",
    icon: "activity",
    mode: "Agent",
    summary: "Single-file HTML dashboard with live filters, dark/light mode, regional KPIs, and Chart.js visuals.",
    prompt:
      "Build an animated interactive HTML operations dashboard (`dashboard.html`) showcasing quarterly service availability, MTTR trends, P1/P2 incident counts by region, and SLA compliance with interactive filters, KPI cards, and visual verification.",
    tags: ["Dashboard", "Charts", "Filters"],
  },
  {
    id: "interactive-playground",
    title: "Architecture & SLO Playground",
    category: "Visualizations & Decks",
    icon: "sparkle",
    mode: "Agent",
    summary: "Interactive sandbox where you tweak traffic, error rates, and failover thresholds live.",
    prompt:
      "/playground Build a single-file interactive HTML SLO & Error Budget Calculator playground where engineers can adjust monthly availability targets, incident duration, and traffic load to visualize burn-rate alerts in real time.",
    tags: ["Playground", "SLO", "Interactive"],
  },
  {
    id: "p1-incident-triage",
    title: "P1 Incident Root-Cause Triage",
    category: "Incident & SRE",
    icon: "alert",
    mode: "Agent",
    summary: "Correlate ServiceNow incidents, Dynatrace traces/logs, recent changes, and runbook steps.",
    prompt:
      "/triage Investigate active high-priority ServiceNow incidents for this application, correlate with Dynatrace problems and error logs, check recent CAB changes in the last 48 hours, and produce a structured root-cause summary with recommended mitigation steps.",
    tags: ["ServiceNow", "Dynatrace", "RCA"],
  },
  {
    id: "executive-outage-update",
    title: "Executive Outage Comms (Humanized)",
    category: "Incident & SRE",
    icon: "chat",
    mode: "Ask",
    summary: "Crisp, jargon-free stakeholder update covering impact, current status, and ETA.",
    prompt:
      "/humanize Draft a concise, executive-ready P1 incident status update for leadership summarizing customer impact, confirmed root cause, active mitigation in progress, next update window, and zero internal jargon.",
    tags: ["Comms", "Leadership", "P1"],
  },
  {
    id: "oncall-runbook",
    title: "Executable On-Call Recovery Runbook",
    category: "Incident & SRE",
    icon: "book",
    mode: "Plan",
    summary: "Step-by-step triage checklist, diagnostic queries, rollback criteria, and escalation matrix.",
    prompt:
      "/runbook Create a comprehensive on-call recovery runbook for high checkout API latency / HTTP 503 spikes, including Dynatrace DQL checks, database connection pool diagnostics, safe rollback gates, and L1/L2/L3 escalation contacts.",
    tags: ["Runbook", "SRE", "Playbook"],
  },
  {
    id: "postmortem-review",
    title: "Blameless Post-Incident Review (PIR)",
    category: "Incident & SRE",
    icon: "file",
    mode: "Plan",
    summary: "Structured timeline, 5-Whys analysis, contributing factors, and tracked preventive actions.",
    prompt:
      "Draft a blameless Post-Incident Review (PIR) template pre-filled with sections for Executive Summary, Detection-to-Recovery Timeline, 5-Whys Root Cause Analysis, What Went Well, What Needs Improvement, and Owner-Assigned Preventive Action Items.",
    tags: ["PIR", "Postmortem", "5-Whys"],
  },
  {
    id: "dynatrace-dql-errors",
    title: "Dynatrace Grail DQL Error Analysis",
    category: "Data & SQL / DQL",
    icon: "activity",
    mode: "Agent",
    summary: "Write and run optimized Dynatrace 8.0.1 Grail DQL to group top errors and latency outliers.",
    prompt:
      "/dql Write a Dynatrace Grail DQL query to inspect ERROR and WARN logs over the last 6 hours, group by service and exception class, compute p95 response times, and highlight the top 5 failing endpoints.",
    tags: ["DQL", "Dynatrace", "Logs"],
  },
  {
    id: "cross-dialect-sql",
    title: "Multi-Dialect SQL Window Functions",
    category: "Data & SQL / DQL",
    icon: "database",
    mode: "Ask",
    summary: "Compare Top-N ranking, deduplication, and rolling averages across MSSQL, Oracle, and Postgres.",
    prompt:
      "Compare Top-N window functions (`ROW_NUMBER`, `DENSE_RANK`, and 7-day rolling averages) across MSSQL (T-SQL), Oracle, and PostgreSQL with clean copyable SQL examples and indexing tips.",
    tags: ["PostgreSQL", "Oracle", "T-SQL"],
  },
  {
    id: "sql-incident-ranking",
    title: "Read-Only SQL Incident Analytics",
    category: "Data & SQL / DQL",
    icon: "database",
    mode: "Agent",
    summary: "Inspect live database schema and run a CTE query ranking incidents by priority and group.",
    prompt:
      "Inspect the live database schema and run a read-only SQL CTE query with window functions ranking ServiceNow incidents by priority, assignment group, and age, then summarize key bottlenecks.",
    tags: ["SQL", "CTE", "Analytics"],
  },
  {
    id: "export-incidents-csv",
    title: "Export ServiceNow Incidents to CSV",
    category: "Data & SQL / DQL",
    icon: "download",
    mode: "Agent",
    summary: "Fetch all incidents and generate a clean, downloadable CSV report with full metadata.",
    prompt:
      "Fetch all ServiceNow incidents (`state='all'`) and write a downloadable CSV file named `incidents-report.csv` containing columns: number, short_description, priority, state, assigned_to, and updated_at.",
    tags: ["CSV", "Export", "ServiceNow"],
  },
  {
    id: "cab-change-request",
    title: "CAB Change Request & Rollback Plan",
    category: "CAB & Knowledge",
    icon: "shield",
    mode: "Plan",
    summary: "Complete ServiceNow CAB change record with risk assessment, validation steps, and backout plan.",
    prompt:
      "/change-request Draft a production ServiceNow CAB Change Request for deploying a zero-downtime database connection pool upgrade, including risk & impact matrix, pre-change checks, step-by-step implementation plan, smoke tests, and instant rollback procedure.",
    tags: ["CAB", "Change", "GxP"],
  },
  {
    id: "servicenow-kb-article",
    title: "ServiceNow Knowledge Base Article",
    category: "CAB & Knowledge",
    icon: "book",
    mode: "Ask",
    summary: "Publishable KB article with symptoms, L1/L2 troubleshooting steps, and escalation criteria.",
    prompt:
      "/kb-article Draft a structured ServiceNow Knowledge Base (KB) article for resolving SSO login & team access permission errors, split into Symptoms, L1 Self-Service Steps, L2 Verification, and Escalation Path.",
    tags: ["KB", "Support", "Docs"],
  },
  {
    id: "web-research-audit",
    title: "Live Website / UI Health Audit",
    category: "Automation & Research",
    icon: "globe",
    mode: "Agent",
    summary: "Open a URL in the built-in browser, capture screenshots, and check for console or HTTP errors.",
    prompt:
      "Open https:// in the built-in browser, take a screenshot, inspect page load health, check for console errors or failed network requests, and summarize findings.",
    tags: ["Browser", "QA", "Audit"],
  },
  {
    id: "python-sandbox-analysis",
    title: "Python Sandbox Data & Anomaly Script",
    category: "Automation & Research",
    icon: "code",
    mode: "Agent",
    summary: "Run safe Python analysis in the isolated session sandbox to crunch metrics and emit reports.",
    prompt:
      "Write and run a Python script in my isolated session sandbox to generate a synthetic 30-day API latency dataset, detect p99 anomaly spikes using z-scores, and export a summary CSV + markdown findings table.",
    tags: ["Python", "Sandbox", "Anomaly"],
  },
];

const CATEGORIES = [
  "All",
  "Visualizations & Decks",
  "Incident & SRE",
  "Data & SQL / DQL",
  "CAB & Knowledge",
  "Automation & Research",
] as const;

export function PromptLibraryModal({
  open,
  onClose,
  onUsePrompt,
}: {
  open: boolean;
  onClose: () => void;
  onUsePrompt: (promptText: string, mode?: CopilotMode) => void;
}) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<(typeof CATEGORIES)[number]>("All");
  const [selected, setSelected] = useState<PromptTemplateItem | null>(null);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return PROMPT_GALLERY.filter((item) => {
      if (category !== "All" && item.category !== category) return false;
      if (!q) return true;
      return (
        item.title.toLowerCase().includes(q) ||
        item.summary.toLowerCase().includes(q) ||
        item.prompt.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q) ||
        item.tags.some((t) => t.toLowerCase().includes(q))
      );
    });
  }, [query, category]);

  if (!open) return null;

  return (
    <Modal
      onClose={() => {
        setSelected(null);
        onClose();
      }}
      title={selected ? selected.title : "Prompt Ideas & Templates"}
      subtitle={
        selected
          ? `${selected.category} · Click "Use Prompt" to copy into your chat box and customize before running`
          : "Click any card to inspect the full prompt, then click Use Prompt to load it into your chat input box."
      }
      extraWide
    >
      {selected ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
            <button type="button" className="btn-back" onClick={() => setSelected(null)}>
              <Icon name="back" size={14} /> All Prompts
            </button>
            <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span className="pill pill-pfizer" style={{ fontSize: 11 }}>
                {selected.category}
              </span>
              <span className="pill pill-teal" style={{ fontSize: 11 }}>
                Recommended: {selected.mode} mode
              </span>
              {selected.tags.map((t) => (
                <span key={t} className="pill pill-neutral" style={{ fontSize: 10.5 }}>
                  {t}
                </span>
              ))}
            </div>
          </div>

          <p style={{ margin: 0, fontSize: 13.5, color: "var(--slate)", lineHeight: 1.5 }}>{selected.summary}</p>

          <div className="prompt-detail-box">
            <div className="prompt-detail-label">Full Prompt</div>
            <pre className="prompt-detail-text">{selected.prompt}</pre>
          </div>

          <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelected(null)}>
              Back
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                const p = selected.prompt;
                const m = selected.mode;
                setSelected(null);
                onClose();
                onUsePrompt(p, m);
              }}
            >
              <Icon name="sparkle" size={14} /> Use Prompt
            </button>
          </div>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
            <div className="pill-tabs" style={{ marginBottom: 0, flexWrap: "wrap" }}>
              {CATEGORIES.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  className="pill-tab"
                  aria-pressed={category === cat}
                  onClick={() => setCategory(cat)}
                  style={{ height: 30, fontSize: 11.5 }}
                >
                  {cat}
                </button>
              ))}
            </div>

            <label className="search-pill" style={{ minWidth: 220, height: 34 }}>
              <Icon name="search" size={14} />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search prompts…"
              />
            </label>
          </div>

          <div className="prompt-gallery-grid">
            {filtered.map((item) => (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                className="prompt-gallery-card"
                onClick={() => setSelected(item)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setSelected(item);
                  }
                }}
              >
                <div className="prompt-card-top">
                  <span className="tile-icon" style={{ width: 32, height: 32, flexShrink: 0 }}>
                    <Icon name={item.icon} size={15} />
                  </span>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <strong className="prompt-card-title">{item.title}</strong>
                    <div style={{ display: "flex", alignItems: "center", gap: 5, marginTop: 2, flexWrap: "wrap" }}>
                      <span className="pill pill-pfizer" style={{ fontSize: 9.5, padding: "1px 6px" }}>
                        {item.mode}
                      </span>
                      <span style={{ fontSize: 11, color: "var(--steel)" }}>{item.category}</span>
                    </div>
                  </div>
                </div>

                <p className="prompt-card-summary">{item.summary}</p>

                <div className="prompt-card-foot">
                  <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                    {item.tags.slice(0, 2).map((t) => (
                      <span key={t} className="pill pill-neutral" style={{ fontSize: 10, padding: "1px 6px" }}>
                        {t}
                      </span>
                    ))}
                  </div>
                  <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                    <span className="prompt-card-view-link">View</span>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      style={{ height: 26, padding: "0 10px", fontSize: 11 }}
                      onClick={(e) => {
                        e.stopPropagation();
                        onClose();
                        onUsePrompt(item.prompt, item.mode);
                      }}
                    >
                      Use
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {filtered.length === 0 ? (
            <div style={{ textAlign: "center", padding: 32, color: "var(--steel)", fontSize: 13 }}>
              No prompt templates match “{query}”.
            </div>
          ) : null}
        </div>
      )}
    </Modal>
  );
}
