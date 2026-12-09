import { useState } from "react";
import { Icon } from "../Icons";
import type { AgentCanvasCapabilityConfig, Team } from "../../types";
import { FRIENDLY_BY_ID } from "./capabilityCatalog";

function ChipListEditor({
  label,
  placeholder,
  values,
  suggestions = [],
  onChange,
}: {
  label: string;
  placeholder: string;
  values: string[];
  suggestions?: string[];
  onChange: (next: string[]) => void;
}) {
  const [draft, setDraft] = useState("");

  function addItem(raw?: string) {
    const val = (raw ?? draft).trim();
    if (!val) return;
    if (!values.includes(val)) onChange([...values, val]);
    if (!raw) setDraft("");
  }

  return (
    <div className="miro-field">
      <span className="miro-field-label">{label}</span>
      <div className="miro-inline-add">
        <input
          className="miro-input is-sm-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder={placeholder}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              addItem();
            }
          }}
        />
        <button
          type="button"
          className="miro-btn miro-btn-secondary is-sm"
          disabled={!draft.trim()}
          onClick={() => addItem()}
        >
          <Icon name="plus" size={13} />
          <span>Add</span>
        </button>
      </div>

      {values.length > 0 ? (
        <div className="miro-chip-row">
          {values.map((v) => (
            <span key={v} className="miro-tag-chip">
              <span>{v}</span>
              <button
                type="button"
                aria-label={`Remove ${v}`}
                onClick={() => onChange(values.filter((x) => x !== v))}
              >
                <Icon name="close" size={10} />
              </button>
            </span>
          ))}
        </div>
      ) : null}

      {suggestions.filter((s) => !values.includes(s)).length > 0 ? (
        <div className="miro-quick-adds">
          <span className="miro-quick-label">Quick add:</span>
          {suggestions
            .filter((s) => !values.includes(s))
            .slice(0, 4)
            .map((s) => (
              <button
                key={s}
                type="button"
                className="miro-quick-chip"
                onClick={() => addItem(s)}
              >
                + {s}
              </button>
            ))}
        </div>
      ) : null}
    </div>
  );
}

function YesNoToggle({
  label,
  helper,
  value,
  onChange,
}: {
  label: string;
  helper?: string;
  value: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <div className="miro-yesno-row">
      <div className="miro-yesno-copy">
        <div className="miro-yesno-title">{label}</div>
        {helper ? <div className="miro-yesno-sub">{helper}</div> : null}
      </div>
      <div className="miro-yesno-pills" role="group" aria-label={label}>
        <button
          type="button"
          className={`miro-yn-btn${value ? " is-active" : ""}`}
          onClick={() => onChange(true)}
        >
          Yes
        </button>
        <button
          type="button"
          className={`miro-yn-btn${!value ? " is-active" : ""}`}
          onClick={() => onChange(false)}
        >
          No
        </button>
      </div>
    </div>
  );
}

function ChoiceCards<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { id: T; title: string; desc: string }[];
  onChange: (next: T) => void;
}) {
  return (
    <div className="miro-field">
      <span className="miro-field-label">{label}</span>
      <div className="miro-choice-stack">
        {options.map((opt) => {
          const active = value === opt.id;
          return (
            <button
              key={opt.id}
              type="button"
              className={`miro-choice-card${active ? " is-selected" : ""}`}
              onClick={() => onChange(opt.id)}
            >
              <span className={`miro-radio-dot${active ? " is-checked" : ""}`} />
              <div className="miro-choice-text">
                <div className="miro-choice-title">{opt.title}</div>
                <div className="miro-choice-desc">{opt.desc}</div>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function MultiPillToggle<T extends string>({
  label,
  values,
  options,
  onChange,
}: {
  label: string;
  values: T[];
  options: { id: T; label: string }[];
  onChange: (next: T[]) => void;
}) {
  function toggle(id: T) {
    const next = values.includes(id) ? values.filter((x) => x !== id) : [...values, id];
    onChange(next.length > 0 ? next : [id]);
  }
  return (
    <div className="miro-field">
      <span className="miro-field-label">{label}</span>
      <div className="miro-pill-check-wrap">
        {options.map((opt) => {
          const active = values.includes(opt.id);
          return (
            <button
              key={opt.id}
              type="button"
              className={`miro-option-pill${active ? " is-active" : ""}`}
              onClick={() => toggle(opt.id)}
            >
              {active ? <Icon name="check" size={11} /> : null}
              <span>{opt.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function CapabilityConfigEditor({
  capId,
  config,
  teams,
  onUpdate,
  onOpenBrowserScript,
}: {
  capId: string;
  config: AgentCanvasCapabilityConfig;
  teams: Team[];
  onUpdate: (patch: Partial<AgentCanvasCapabilityConfig>) => void;
  onOpenBrowserScript?: () => void;
}) {
  const meta = FRIENDLY_BY_ID[capId];
  if (!meta) return null;
  const c = { ...meta.defaultConfig, ...config };
  const teamQueueSuggestions = Array.from(
    new Set([
      ...teams.map((t) => t.name),
      "Digital Patient Experience",
      "Global Supply Operations",
      "Cloud Platform SRE",
    ]),
  );

  return (
    <div className="miro-config-body">
      {/* 1. ServiceNow Read-Only */}
      {capId === "conn_snow_read" ? (
        <>
          <div className="miro-config-section">
            <YesNoToggle
              label="Get list of tickets for particular queue?"
              helper="Fetch open tickets automatically from one or more ServiceNow assignment queues."
              value={c.list_queue_tickets !== false}
              onChange={(v) => onUpdate({ list_queue_tickets: v })}
            />
            {c.list_queue_tickets !== false ? (
              <div className="miro-config-sub">
                <ChipListEditor
                  label="ServiceNow Queues"
                  placeholder="Type assignment queue name…"
                  values={c.queues ?? []}
                  suggestions={teamQueueSuggestions}
                  onChange={(queues) => onUpdate({ queues })}
                />
                <MultiPillToggle
                  label="Ticket Types to Read"
                  values={c.ticket_types ?? ["incidents"]}
                  options={[
                    { id: "incidents", label: "Incidents" },
                    { id: "changes", label: "Change Requests" },
                    { id: "requests", label: "Service Requests" },
                  ]}
                  onChange={(ticket_types) => onUpdate({ ticket_types })}
                />
              </div>
            ) : null}
          </div>

          <div className="miro-config-section">
            <YesNoToggle
              label="Get detail of a particular Incident?"
              helper="Inspect full work notes, priority, CI, and timeline for specific Incident IDs."
              value={c.fetch_incident_detail !== false}
              onChange={(v) => onUpdate({ fetch_incident_detail: v })}
            />
            {c.fetch_incident_detail !== false ? (
              <div className="miro-config-sub">
                <ChoiceCards
                  label="How will the Incident ID be provided?"
                  value={c.incident_input_source ?? "prompt"}
                  options={[
                    {
                      id: "prompt",
                      title: "From User Prompt",
                      desc: "Extract INC numbers directly from what the user asks in chat.",
                    },
                    {
                      id: "approval_prompt",
                      title: "Ask User (Approval / Input Guard)",
                      desc: "Pause and prompt the user to select or type the Incident number.",
                    },
                    {
                      id: "csv",
                      title: "From Uploaded CSV File",
                      desc: "Read a batch of Incident numbers from a CSV the user uploads.",
                    },
                  ]}
                  onChange={(incident_input_source) => onUpdate({ incident_input_source })}
                />
                {c.incident_input_source === "csv" ? (
                  <label className="miro-field">
                    <span className="miro-field-label">CSV Column Name</span>
                    <input
                      className="miro-input is-sm-input"
                      value={c.csv_column ?? "incident_number"}
                      onChange={(e) => onUpdate({ csv_column: e.target.value })}
                      placeholder="e.g. incident_number"
                    />
                  </label>
                ) : null}
              </div>
            ) : null}
          </div>
        </>
      ) : null}

      {/* 2. ServiceNow Write */}
      {capId === "conn_snow_write" ? (
        <>
          <MultiPillToggle
            label="Allowed ServiceNow Write Actions"
            values={c.write_actions ?? ["work_note"]}
            options={[
              { id: "work_note", label: "Add Work Notes" },
              { id: "update_incident", label: "Update Incident" },
              { id: "create_incident", label: "Create Incident" },
              { id: "create_change", label: "Create Change Request" },
            ]}
            onChange={(write_actions) => onUpdate({ write_actions })}
          />
          <YesNoToggle
            label="Require preview & human approval?"
            helper="Shows the exact payload for explicit Allow Once / Deny before writing."
            value={c.require_approval_note !== false}
            onChange={(v) => onUpdate({ require_approval_note: v })}
          />
          <label className="miro-field">
            <span className="miro-field-label">Default Assignment Queue (Optional)</span>
            <input
              className="miro-input is-sm-input"
              value={c.default_queue ?? ""}
              onChange={(e) => onUpdate({ default_queue: e.target.value })}
              placeholder="e.g. Digital Patient Experience"
            />
          </label>
        </>
      ) : null}

      {/* 3. Database Read-Only */}
      {capId === "conn_db_readonly" ? (
        <>
          <MultiPillToggle
            label="SQL Dialect"
            values={[c.db_dialect ?? "auto"]}
            options={[
              { id: "auto", label: "Auto-detect" },
              { id: "postgres", label: "PostgreSQL" },
              { id: "oracle", label: "Oracle" },
              { id: "mssql", label: "MSSQL" },
              { id: "snowflake", label: "Snowflake" },
            ]}
            onChange={(arr) => onUpdate({ db_dialect: arr[arr.length - 1] })}
          />
          <ChipListEditor
            label="Allowed Schemas / Tables (Blank = All Read-Only)"
            placeholder="e.g. ops_metrics, cmdb_assets"
            values={c.allowed_tables ?? []}
            suggestions={["ops_metrics", "incident_sla", "service_latency"]}
            onChange={(allowed_tables) => onUpdate({ allowed_tables })}
          />
          <ChoiceCards
            label="How should query parameters be supplied?"
            value={c.sql_input_source ?? "prompt"}
            options={[
              { id: "prompt", title: "From User Prompt", desc: "Generate safe SELECT queries from the question." },
              { id: "approval_prompt", title: "Confirm SQL via Input Guard", desc: "Show SQL and ask user to approve before running." },
              { id: "csv", title: "Filter Using Uploaded CSV", desc: "Use IDs or filters from a user-uploaded CSV." },
            ]}
            onChange={(sql_input_source) => onUpdate({ sql_input_source })}
          />
        </>
      ) : null}

      {/* 4. Dynatrace Fetch Logs */}
      {capId === "conn_dynatrace_logs" ? (
        <>
          <MultiPillToggle
            label="Telemetry to Fetch"
            values={c.dt_targets ?? ["problems", "logs", "metrics"]}
            options={[
              { id: "problems", label: "Active Problems" },
              { id: "logs", label: "Error Logs (DQL)" },
              { id: "metrics", label: "Latency & Error Metrics" },
            ]}
            onChange={(dt_targets) => onUpdate({ dt_targets })}
          />
          <MultiPillToggle
            label="Default Lookback Window"
            values={[c.dt_timeframe ?? "2h"]}
            options={[
              { id: "30m", label: "30 min" },
              { id: "2h", label: "2 hours" },
              { id: "24h", label: "24 hours" },
              { id: "7d", label: "7 days" },
            ]}
            onChange={(arr) => onUpdate({ dt_timeframe: arr[arr.length - 1] })}
          />
          <ChoiceCards
            label="Log Severity Filter"
            value={c.dt_log_level ?? "error_warn"}
            options={[
              { id: "error_warn", title: "ERROR & WARN", desc: "Balanced noise-to-signal for incident RCA." },
              { id: "error_only", title: "ERROR / SEVERE Only", desc: "Strict failure-only logs for rapid triage." },
              { id: "all", title: "All Log Levels", desc: "Include INFO traces when debugging flows." },
            ]}
            onChange={(dt_log_level) => onUpdate({ dt_log_level })}
          />
          <ChipListEditor
            label="Target Services / Entities (Optional)"
            placeholder="e.g. SERVICE-PATIENT-PORTAL"
            values={c.dt_entities ?? []}
            onChange={(dt_entities) => onUpdate({ dt_entities })}
          />
        </>
      ) : null}

      {/* 5. Read NAS Logs */}
      {capId === "conn_nas_logs" ? (
        <>
          <ChipListEditor
            label="NAS Log Paths / File Patterns"
            placeholder="e.g. /mnt/nas/logs/checkout/*.log"
            values={c.nas_paths ?? []}
            suggestions={["/mnt/nas/app-logs/*.log", "/mnt/nas/batch/errors.log"]}
            onChange={(nas_paths) => onUpdate({ nas_paths })}
          />
          <ChoiceCards
            label="How should logs be inspected?"
            value={c.nas_mode ?? "tail_errors"}
            options={[
              { id: "tail_errors", title: "Tail Recent Errors", desc: "Read latest error & exception blocks automatically." },
              { id: "search_prompt", title: "Search by Trace / Keyword from Prompt", desc: "Filter log lines matching user-provided correlation IDs." },
              { id: "uploaded_archive", title: "Parse User-Uploaded Log Archive", desc: "Inspect .log / .txt / .csv bundles attached in chat." },
            ]}
            onChange={(nas_mode) => onUpdate({ nas_mode })}
          />
        </>
      ) : null}

      {/* 6. Send Teams Message (Webhook) */}
      {capId === "conn_teams_webhook" ? (
        <>
          <label className="miro-field">
            <span className="miro-field-label">Target Teams Channel</span>
            <input
              className="miro-input is-sm-input"
              value={c.teams_channel ?? "#ops-incident-updates"}
              onChange={(e) => onUpdate({ teams_channel: e.target.value })}
              placeholder="e.g. #p1-war-room"
            />
          </label>
          <label className="miro-field">
            <span className="miro-field-label">Webhook Secret / Alias</span>
            <input
              className="miro-input is-sm-input"
              value={c.teams_webhook_alias ?? "TEAMS_WEBHOOK_OPS"}
              onChange={(e) => onUpdate({ teams_webhook_alias: e.target.value })}
              placeholder="e.g. TEAMS_WEBHOOK_WAR_ROOM"
            />
          </label>
          <ChoiceCards
            label="When should the Teams message be posted?"
            value={c.teams_trigger ?? "approval"}
            options={[
              { id: "approval", title: "Pause for Human Approval (Recommended)", desc: "Preview the Adaptive Card and confirm before posting." },
              { id: "p1_only", title: "Only on P1 / Critical Findings", desc: "Send alert card only when critical impact is confirmed." },
              { id: "always", title: "Summary at End of Run", desc: "Draft a digest message after every run completes." },
            ]}
            onChange={(teams_trigger) => onUpdate({ teams_trigger })}
          />
        </>
      ) : null}

      {/* 7. Use Browser */}
      {capId === "tool_use_browser" ? (
        <>
          <div className="miro-bscript-callout">
            <div className="miro-bscript-callout-top">
              <div>
                <div className="miro-yesno-title">Navigation &amp; Playwright Script</div>
                <div className="miro-yesno-sub">
                  {c.browser_script && c.browser_script.steps.length > 0
                    ? `"${c.browser_script.name}" · ${c.browser_script.steps.length} steps (${c.browser_script.language === "typescript" ? "TypeScript" : "Python"}${c.browser_script.last_tested_ok ? " · Tested OK" : ""})`
                    : "Create manual steps or upload a TXT, CSV, or Excel playbook, then test & refine into a Playwright script."}
                </div>
              </div>
            </div>
            <button
              type="button"
              className="miro-btn miro-btn-primary is-sm"
              style={{ alignSelf: "flex-start" }}
              onClick={() => onOpenBrowserScript?.()}
            >
              <Icon name="code" size={13} />
              <span>
                {c.browser_script && c.browser_script.steps.length > 0
                  ? "Edit & Test Browsing Script"
                  : "Create Browsing Script"}
              </span>
            </button>
          </div>

          <ChoiceCards
            label="How will target URLs be provided?"
            value={c.browser_url_source ?? "prompt"}
            options={[
              { id: "prompt", title: "From User Prompt", desc: "Navigate to URLs mentioned in chat." },
              { id: "fixed_urls", title: "Fixed Starting URLs", desc: "Always inspect specific internal portals or status pages." },
              { id: "approval_prompt", title: "Ask User for Target URL", desc: "Prompt user to confirm or enter the page URL first." },
            ]}
            onChange={(browser_url_source) => onUpdate({ browser_url_source })}
          />
          {c.browser_url_source === "fixed_urls" ? (
            <ChipListEditor
              label="Starting URLs"
              placeholder="https://status.pfizer.internal"
              values={c.browser_urls ?? []}
              onChange={(browser_urls) => onUpdate({ browser_urls })}
            />
          ) : null}
          <MultiPillToggle
            label="Browser Actions"
            values={c.browser_actions ?? ["extract", "screenshot"]}
            options={[
              { id: "extract", label: "Extract Data" },
              { id: "screenshot", label: "Capture Screenshots" },
              { id: "navigate", label: "Click & Navigate" },
            ]}
            onChange={(browser_actions) => onUpdate({ browser_actions })}
          />
        </>
      ) : null}

      {/* 8. Create HTML Presentation */}
      {capId === "tool_html_presentation" ? (
        <>
          <ChoiceCards
            label="Presentation Input Source"
            value={c.pres_source ?? "prompt_findings"}
            options={[
              { id: "prompt_findings", title: "Prompt & Live Findings", desc: "Synthesize deck from user request and connected tools." },
              { id: "uploaded_file", title: "Uploaded PDF / CSV / Excel", desc: "Turn an uploaded report or dataset into 16:9 slides." },
              { id: "approval_prompt", title: "Ask User for Outline First", desc: "Confirm slide outline before rendering the final HTML deck." },
            ]}
            onChange={(pres_source) => onUpdate({ pres_source })}
          />
          <MultiPillToggle
            label="Slide Length"
            values={[c.pres_slides ?? "5-8"]}
            options={[
              { id: "5-8", label: "5–8 Slides" },
              { id: "8-12", label: "8–12 Slides" },
              { id: "custom", label: "Custom" },
            ]}
            onChange={(arr) => onUpdate({ pres_slides: arr[arr.length - 1] })}
          />
          <MultiPillToggle
            label="Deck Theme"
            values={[c.pres_theme ?? "pfizer_light"]}
            options={[
              { id: "pfizer_light", label: "Pfizer Light" },
              { id: "executive_dark", label: "Executive Dark" },
              { id: "toggle", label: "Light / Dark Toggle" },
            ]}
            onChange={(arr) => onUpdate({ pres_theme: arr[arr.length - 1] })}
          />
        </>
      ) : null}

      {/* 9. Create Presentation */}
      {capId === "tool_presentation" ? (
        <>
          <ChoiceCards
            label="Target Audience"
            value={c.pres_audience ?? "executive"}
            options={[
              { id: "executive", title: "Executive Leadership", desc: "High-level KPIs, business impact & crisp decisions." },
              { id: "cab_review", title: "CAB / Release Board", desc: "Change readiness, GxP validation & rollback checks." },
              { id: "engineering", title: "Engineering Post-Mortem", desc: "Timeline, root cause & remediation action items." },
            ]}
            onChange={(pres_audience) => onUpdate({ pres_audience })}
          />
          <ChipListEditor
            label="Required Slide Sections"
            placeholder="e.g. Financial Impact"
            values={c.pres_sections ?? ["Executive Summary", "Key Metrics", "Risks & Next Steps"]}
            onChange={(pres_sections) => onUpdate({ pres_sections })}
          />
        </>
      ) : null}

      {/* 10. Create Visuals */}
      {capId === "tool_create_visuals" ? (
        <>
          <ChoiceCards
            label="Primary Visual Style"
            value={c.visual_type ?? "dashboard"}
            options={[
              { id: "dashboard", title: "Interactive KPI Dashboard", desc: "Charts, metric cards & filterable tables." },
              { id: "architecture", title: "Architecture / Flow Visual", desc: "Interactive system topology & data flow visual." },
              { id: "sequence", title: "Incident / Process Timeline", desc: "Step-by-step detection, triage & recovery flow." },
              { id: "infographic", title: "Executive Infographic", desc: "Rich storytelling visual built from PDFs or metrics." },
            ]}
            onChange={(visual_type) => onUpdate({ visual_type })}
          />
          <YesNoToggle
            label="Auto-verify visual layout before delivery?"
            helper="Opens the rendered visual in the built-in browser to verify zero overlaps."
            value={c.visual_verify !== false}
            onChange={(v) => onUpdate({ visual_verify: v })}
          />
        </>
      ) : null}

      {/* 11. Python Sandbox */}
      {capId === "tool_python_sandbox" ? (
        <>
          <MultiPillToggle
            label="Analysis Tasks"
            values={c.py_tasks ?? ["profiling", "anomaly"]}
            options={[
              { id: "profiling", label: "CSV / Excel Profiling" },
              { id: "anomaly", label: "Anomaly Detection" },
              { id: "csv_export", label: "Summary CSV Export" },
            ]}
            onChange={(py_tasks) => onUpdate({ py_tasks })}
          />
          <YesNoToggle
            label="Allow requesting packages in session .venv?"
            helper="Pauses for user approval before installing extra libraries in the isolated sandbox."
            value={c.py_allow_venv_install !== false}
            onChange={(v) => onUpdate({ py_allow_venv_install: v })}
          />
        </>
      ) : null}

      {/* Transparent mapping footer (zero backend tool changes!) */}
      <div className="miro-underlying-box">
        <span className="miro-underlying-label">Underlying runtime tools (unchanged):</span>
        <div className="miro-underlying-pills">
          {meta.underlyingTools.map((t) => (
            <code key={t}>{t}</code>
          ))}
        </div>
      </div>
    </div>
  );
}
