import { Icon } from "../Icons";
import type {
  AgentCanvasCapabilityConfig,
  AgentDefinition,
  ModelOption,
  Team,
  WorkflowNodeData,
  WorkflowNodeDef,
  WorkflowStepRunItem,
} from "../../types";
import { CapabilityConfigEditor } from "./CapabilityConfigEditor";
import { FRIENDLY_BY_ID } from "./capabilityCatalog";

const OUTPUT_FORMAT_CHOICES = [
  "Markdown Report",
  "Interactive HTML Dashboard",
  "16:9 Slide Deck",
  "Interactive Diagram",
  "CSV / Table Export",
];

export function WorkflowInspector({
  node,
  allNodes,
  agents,
  teams,
  models,
  stepRun,
  onUpdateNode,
  onDeleteNode,
  onBackToSettings,
  onOpenBrowserScript,
}: {
  node: WorkflowNodeDef;
  allNodes: WorkflowNodeDef[];
  agents: AgentDefinition[];
  teams: Team[];
  models: ModelOption[];
  stepRun?: WorkflowStepRunItem;
  onUpdateNode: (nodeId: string, patch: Partial<WorkflowNodeData>) => void;
  onDeleteNode: (nodeId: string) => void;
  onBackToSettings: () => void;
  onOpenBrowserScript: (nodeId: string) => void;
}) {
  const d = node.data;
  const variableChips = [
    "{{trigger.prompt}}",
    "{{trigger.app_name}}",
    "{{previous.output}}",
    ...allNodes
      .filter((n) => n.id !== node.id && n.type !== "trigger" && n.type !== "output")
      .slice(0, 4)
      .map((n) => (n.type === "approval" ? `{{${n.id}.user_input}}` : `{{${n.id}.output}}`)),
  ];

  const selectableAgents = agents.filter((a) => a.kind !== "workflow" && a.slug !== "prime");

  function appendVar(field: "instructions" | "prompt_question", token: string) {
    const cur = String(d[field] || "");
    const next = cur ? `${cur} ${token}` : token;
    onUpdateNode(node.id, { [field]: next });
  }

  return (
    <div className="miro-form-stack">
      <div className="miro-inspector-bar">
        <button
          type="button"
          className="miro-btn miro-btn-secondary is-sm"
          onClick={onBackToSettings}
        >
          <Icon name="back" size={13} />
          <span>Workflow Info</span>
        </button>
        <span className="studio-status-chip tone-lavender" style={{ textTransform: "capitalize" }}>
          {node.type}
        </span>
      </div>

      {/* Live / Replayed Step I/O Output Card */}
      {stepRun ? (
        <div className={`wf-io-card is-${stepRun.status}`}>
          <div className="wf-io-head">
            <span className="wf-io-title">
              <Icon
                name={stepRun.status === "done" ? "check" : stepRun.status === "approval" ? "shield" : "alert"}
                size={12}
              />
              <span>Last Run Output ({stepRun.status})</span>
            </span>
            <span className="wf-io-dur">
              {stepRun.branch_taken ? `${stepRun.branch_taken.toUpperCase()} · ` : ""}
              {stepRun.duration_ms}ms
            </span>
          </div>
          {stepRun.output_text ? (
            <div className="wf-io-body">{stepRun.output_text.slice(0, 900)}</div>
          ) : null}
        </div>
      ) : null}

      <div className="miro-card-flat">
        <label className="miro-field">
          <span className="miro-field-label">Step Label</span>
          <input
            className="miro-input is-sm-input"
            value={d.label || ""}
            onChange={(e) => onUpdateNode(node.id, { label: e.target.value })}
            placeholder="Step name…"
          />
        </label>

        {/* 1. Trigger Config */}
        {node.type === "trigger" ? (
          <>
            <div className="miro-field">
              <span className="miro-field-label">How This Workflow Starts</span>
              <div className="miro-choice-stack">
                {[
                  { id: "prompt", title: "Chat Prompt", desc: "Triggered on demand from Home Chat, Command Center, or Prime." },
                  { id: "app_context", title: "Active App Context", desc: "Inherits active ServiceNow CI, assignment queue & Dynatrace entity." },
                  { id: "csv_batch", title: "Uploaded CSV / Excel Batch", desc: "User attaches a CSV/Excel file with ticket IDs or data rows." },
                  { id: "slash", title: "Slash Command", desc: "Quick-run via /workflow-slug inside the chat composer." },
                ].map((opt) => {
                  const active = (d.trigger_type || "prompt") === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      className={`miro-choice-card${active ? " is-selected" : ""}`}
                      onClick={() => onUpdateNode(node.id, { trigger_type: opt.id as WorkflowNodeData["trigger_type"] })}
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
            {d.trigger_type === "slash" ? (
              <label className="miro-field">
                <span className="miro-field-label">Slash Command Alias</span>
                <input
                  className="miro-input is-sm-input"
                  value={d.slash_command || ""}
                  onChange={(e) => onUpdateNode(node.id, { slash_command: e.target.value })}
                  placeholder="/p1-rca"
                />
              </label>
            ) : null}
          </>
        ) : null}

        {/* 2. Connector or Simple Tool Config (Reuses Phase 1.5 Guided Configurator!) */}
        {(node.type === "connector" || node.type === "tool") && d.capability_id ? (
          <CapabilityConfigEditor
            capId={d.capability_id}
            config={d.capability_config ?? FRIENDLY_BY_ID[d.capability_id]?.defaultConfig ?? {}}
            teams={teams}
            onUpdate={(patch: Partial<AgentCanvasCapabilityConfig>) =>
              onUpdateNode(node.id, {
                capability_config: {
                  ...(FRIENDLY_BY_ID[d.capability_id!]?.defaultConfig ?? {}),
                  ...(d.capability_config ?? {}),
                  ...patch,
                },
              })
            }
            onOpenBrowserScript={
              d.capability_id === "tool_use_browser"
                ? () => onOpenBrowserScript(node.id)
                : undefined
            }
          />
        ) : null}

        {/* 3. Specialist Agent Step */}
        {node.type === "agent" ? (
          <>
            <label className="miro-field">
              <span className="miro-field-label">Specialist Agent</span>
              <select
                className="miro-input is-sm-input"
                value={d.agent_slug || "itsm"}
                onChange={(e) => onUpdateNode(node.id, { agent_slug: e.target.value })}
              >
                {selectableAgents.map((ag) => (
                  <option key={ag.slug} value={ag.slug}>
                    {ag.name} — {ag.role}
                  </option>
                ))}
              </select>
            </label>

            <label className="miro-field">
              <span className="miro-field-label">Step Instructions</span>
              <textarea
                className="miro-textarea"
                rows={4}
                value={d.instructions || ""}
                onChange={(e) => onUpdateNode(node.id, { instructions: e.target.value })}
                placeholder="Tell this specialist what to do with prior step findings…"
              />
            </label>

            <div className="miro-quick-adds">
              <span className="miro-quick-label">Insert variable:</span>
              {variableChips.map((tok) => (
                <button
                  key={tok}
                  type="button"
                  className="miro-quick-chip"
                  onClick={() => appendVar("instructions", tok)}
                >
                  {tok}
                </button>
              ))}
            </div>

            <label className="miro-field">
              <span className="miro-field-label">Model Override (Optional)</span>
              <select
                className="miro-input is-sm-input"
                value={d.model || ""}
                onChange={(e) => onUpdateNode(node.id, { model: e.target.value })}
              >
                <option value="">Workflow / Workspace Default</option>
                {models.map((m) => (
                  <option key={m.ref} value={m.ref}>
                    {m.label} ({m.provider_label})
                  </option>
                ))}
              </select>
            </label>
          </>
        ) : null}

        {/* 4. Conditional If / Else Router */}
        {node.type === "condition" ? (
          <>
            <div className="miro-field">
              <span className="miro-field-label">Evaluation Mode</span>
              <div className="miro-segmented is-two">
                <button
                  type="button"
                  className={`miro-seg-btn${(d.condition_mode || "rule") === "rule" ? " is-active" : ""}`}
                  onClick={() => onUpdateNode(node.id, { condition_mode: "rule" })}
                >
                  Simple Rule
                </button>
                <button
                  type="button"
                  className={`miro-seg-btn${d.condition_mode === "ai" ? " is-active" : ""}`}
                  onClick={() => onUpdateNode(node.id, { condition_mode: "ai" })}
                >
                  Plain-English AI
                </button>
              </div>
            </div>

            {(d.condition_mode || "rule") === "rule" ? (
              <>
                <label className="miro-field">
                  <span className="miro-field-label">Condition Rule</span>
                  <select
                    className="miro-input is-sm-input"
                    value={d.operator || "priority_p1"}
                    onChange={(e) => onUpdateNode(node.id, { operator: e.target.value as WorkflowNodeData["operator"] })}
                  >
                    <option value="priority_p1">P1 / Critical Severity Detected</option>
                    <option value="contains">Previous Output Contains Text</option>
                    <option value="not_contains">Previous Output Does NOT Contain</option>
                    <option value="equals">Equals Exact Value</option>
                    <option value="gt">First Metric Value Greater Than (&gt;)</option>
                    <option value="lt">First Metric Value Less Than (&lt;)</option>
                    <option value="regex">Matches Regular Expression</option>
                  </select>
                </label>

                {d.operator !== "priority_p1" ? (
                  <label className="miro-field">
                    <span className="miro-field-label">Compare Value</span>
                    <input
                      className="miro-input is-sm-input"
                      value={d.expected_value || ""}
                      onChange={(e) => onUpdateNode(node.id, { expected_value: e.target.value })}
                      placeholder="e.g. error, High, 500"
                    />
                  </label>
                ) : null}
              </>
            ) : (
              <label className="miro-field">
                <span className="miro-field-label">Yes / No Question for AI Router</span>
                <textarea
                  className="miro-textarea"
                  rows={3}
                  value={d.ai_question || ""}
                  onChange={(e) => onUpdateNode(node.id, { ai_question: e.target.value })}
                  placeholder="e.g. Did Dynatrace report an active outage or HTTP 5xx error spike?"
                />
              </label>
            )}
          </>
        ) : null}

        {/* 5. Human Approval / Interactive Input Gate */}
        {node.type === "approval" ? (
          <>
            <div className="miro-field">
              <span className="miro-field-label">Gate Type</span>
              <div className="miro-segmented is-two">
                <button
                  type="button"
                  className={`miro-seg-btn${(d.gate_mode || "approval") === "approval" ? " is-active" : ""}`}
                  onClick={() => onUpdateNode(node.id, { gate_mode: "approval" })}
                >
                  Approve / Deny
                </button>
                <button
                  type="button"
                  className={`miro-seg-btn${d.gate_mode === "input" ? " is-active" : ""}`}
                  onClick={() => onUpdateNode(node.id, { gate_mode: "input" })}
                >
                  Ask User Input
                </button>
              </div>
            </div>

            <label className="miro-field">
              <span className="miro-field-label">
                {d.gate_mode === "input" ? "Question Shown to User" : "Approval Prompt Message"}
              </span>
              <textarea
                className="miro-textarea"
                rows={3}
                value={d.prompt_question || ""}
                onChange={(e) => onUpdateNode(node.id, { prompt_question: e.target.value })}
                placeholder={
                  d.gate_mode === "input"
                    ? "e.g. Enter the target ServiceNow Incident ID to inspect:"
                    : "e.g. Approve posting RCA work note to ServiceNow?"
                }
              />
            </label>

            {d.gate_mode === "input" ? (
              <label className="miro-field">
                <span className="miro-field-label">Input Placeholder</span>
                <input
                  className="miro-input is-sm-input"
                  value={d.input_placeholder || ""}
                  onChange={(e) => onUpdateNode(node.id, { input_placeholder: e.target.value })}
                  placeholder="e.g. INC0012948"
                />
              </label>
            ) : null}
          </>
        ) : null}

        {/* 6. Output Delivery */}
        {node.type === "output" ? (
          <div className="miro-field">
            <span className="miro-field-label">Primary Deliverable Format</span>
            <div className="miro-pill-check-wrap">
              {OUTPUT_FORMAT_CHOICES.map((fmt) => {
                const active = (d.output_format || "Markdown Report") === fmt;
                return (
                  <button
                    key={fmt}
                    type="button"
                    className={`miro-option-pill${active ? " is-active" : ""}`}
                    onClick={() => onUpdateNode(node.id, { output_format: fmt })}
                  >
                    {active ? <Icon name="check" size={11} /> : null}
                    <span>{fmt}</span>
                  </button>
                );
              })}
            </div>
          </div>
        ) : null}

        {node.type !== "trigger" ? (
          <button
            type="button"
            className="miro-btn miro-btn-secondary is-sm"
            style={{ alignSelf: "flex-start" }}
            onClick={() => onDeleteNode(node.id)}
          >
            <Icon name="close" size={13} />
            <span>Remove Step</span>
          </button>
        ) : null}
      </div>
    </div>
  );
}
